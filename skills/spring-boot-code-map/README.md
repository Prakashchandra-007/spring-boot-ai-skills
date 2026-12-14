# spring-boot-code-map

Builds a clickable, offline HTML map of a Spring Boot / Java codebase: modules, classes, functions, calls and full flows, with plain-English descriptions, an API/jobs index, guided flows and "what changed" tracking.

- `SKILL.md`: instructions the AI assistant follows
- `scripts/scan.py`: parses the Java code (incremental, stdlib only, offline)
- `scripts/describe.py`: manages descriptions in batches; also `endpoints` and `trace` helpers
- `scripts/build.py`: writes `.project-map/project-map.html`
- `scripts/code_map/`: the package the three scripts are built on
- `assets/viewer.html`: the page template
- `tests/`: unit tests, golden-output tests, fixture projects and a browser test of the page (`tests/viewer/`)

See the [main README](../../README.md) for screenshots, install and usage.

## How the scanner works

`scan.py` is a thin command line over `scripts/code_map/`, one module per step:

| Step | Module | What it does |
|---|---|---|
| 1 | `project_files` | Finds `.java` files, build modules, Spring Boot / Java versions, `application*.yml/properties` |
| 2 | `java_source`, `java_parser` | Masks comments and strings, then reads classes, fields, methods and the calls in each body. Results are cached per file (`parse_cache`) |
| 3 | `class_index` | Looks classes up by name through imports and packages; links superclasses and interfaces |
| 4 | `layers`, `modules` | Decides each class's layer (controller, service, ...) and groups classes into business modules |
| 5 | `spring_wiring` | Bean names, `@Primary`, `@Qualifier`, `@Bean` factories, Actuator beans, constants and `${...}` values |
| 6 | `call_graph` | Resolves every call to the method it reaches (including the implementation behind an interface) or to Kafka / HTTP / SQL |
| 7 | `entry_points`, `cross_links`, `aspects` | API endpoints and triggers; Feign client to API and message to listener links; which methods each AOP advice wraps |
| 8 | `changes`, `output`, `scanner` | Diff against the previous scan, write `data.json` and `history.json` |

`describe.py` and `build.py` use `code_map/descriptions.py` (which items need a description, in what order, and what the writer is shown) and `code_map/page.py` (embeds the data in `assets/viewer.html`).

## How the page works

`build.py` puts the scan data into `assets/viewer.html` and writes one self-contained file: plain JavaScript and CSS, no libraries, no network. The script is a small hash router (`#/m/<module>`, `#/c/<class>/<function>`, `#/t/<function>`, `#/endpoints`, `#/flows`, `#/changes`); each view renders cards into columns, the side panel and the breadcrumbs, and arrows are drawn afterwards in an SVG layer from the cards' positions. The header comment of the script lists the routes and the fields of `data.json` it reads.

The parser is regex-based on purpose (no dependencies, never fails on unfamiliar code). Its known limits are pinned by tests: a call on a call result (`load(id).total()`) is followed only while each call returns a project class, so chains through `Optional`, collections or inherited Spring Data methods stop there, and `@RequestMapping(method = {GET, POST})` shows only the first verb.

## Development

Everything runs with the Python standard library (3.8+); the linters are only needed for development.

```bash
cd skills/spring-boot-code-map
python3 -m unittest discover -s tests        # unit tests + golden-output tests
ruff check . && ruff format --check .        # lint and formatting (pip install ruff==0.16.9 mypy==2.3.1)
mypy --strict scripts/code_map scripts/scan.py scripts/describe.py scripts/build.py
```

The page has a browser test that opens the built maps of the demo shop and the fixture projects, visits every view, checks that nothing throws and that every arrow joins two visible cards, and clicks and types through search, the API filter, module, class and function navigation, callers and callees, the APIs page, flows and What changed. It needs Node 18+ and is not required to use the skill:

```bash
cd tests/viewer && npm install && npx playwright install chromium && npm test
```

`tests/test_golden.py` scans the demo shop and `tests/fixtures/edge-project` and compares the result with `tests/golden/*.json`. If you change the scanner's output on purpose, run `python3 tests/update_golden.py` and commit the golden diff with your change so reviewers can see exactly what moved.

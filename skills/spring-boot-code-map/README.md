# spring-boot-code-map

Builds a clickable, offline HTML map of a Spring Boot / Java codebase: modules → classes → functions → calls → full flows, with plain-English descriptions, an API/jobs index, guided flows and "what changed" tracking.

- `SKILL.md`: instructions the AI assistant follows
- `scripts/scan.py`: parses the Java code (incremental, stdlib only, offline); the work is done by the `scripts/code_map/` package
- `scripts/describe.py`: manages descriptions in batches; also `endpoints` and `trace` helpers
- `scripts/build.py`: writes `.project-map/project-map.html`
- `assets/viewer.html`: the page template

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

The parser is regex-based on purpose (no dependencies, never fails on unfamiliar code). Its known limits are pinned by tests: calls chained on a call result (`find(id).orElseThrow()`) are not recorded, and only the first path of `@GetMapping({"/a", "/b"})` is used.

## Development

Everything runs with the Python standard library (3.8+); the linters are only needed for development.

```bash
cd skills/spring-boot-code-map
python3 -m unittest discover -s tests        # unit tests + golden-output tests
ruff check . && ruff format --check .        # lint and formatting (pip install ruff)
mypy --strict scripts/code_map scripts/scan.py
```

`tests/test_golden.py` scans the demo shop and `tests/fixtures/edge-project` and compares the result with `tests/golden/*.json`. If you change the scanner's output on purpose, run `python3 tests/update_golden.py` and commit the golden diff with your change so reviewers can see exactly what moved.

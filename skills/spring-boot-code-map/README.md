# spring-boot-code-map

Builds a clickable, offline HTML map of a Spring Boot / Java codebase: modules → classes → functions → calls → full flows, with plain-English descriptions, an API/jobs index, guided flows and "what changed" tracking.

- `SKILL.md`: instructions the AI assistant follows
- `scripts/scan.py`: parses the Java code (incremental, stdlib only, offline)
- `scripts/describe.py`: manages descriptions in batches; also `endpoints` and `trace` helpers
- `scripts/build.py`: writes `.project-map/project-map.html`
- `assets/viewer.html`: the page template

See the [main README](../../README.md) for screenshots, install and usage.

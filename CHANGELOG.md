# Changelog

## Unreleased

### Changed
- The license is now the Apache License 2.0 (was MIT), with a `NOTICE` file that copies and changed
  versions must keep. The README says how to credit the project and links to GitHub Sponsors.
- `scan.py` was split from one 1,600-line file into the `scripts/code_map/` package (one module per step, typed,
  checked with `mypy --strict` and ruff). `describe.py` and `build.py` were rewritten the same way and share
  the description logic in `code_map/descriptions.py` and `code_map/page.py`. The output of all three scripts
  is unchanged: scan output was compared with the previous version on the demo shop and six open-source
  projects, `describe.py` and `build.py` output on the demo shop and three of them.
- The map page's script (`assets/viewer.html`) was rewritten for readability: descriptive names, one
  function per view, a header documenting routes and data, formatted CSS and no inline styles. Every view of
  the demo shop and the fixture project renders the same as before (DOM compared on 522 views, screenshots on
  about 200). The empty flows page now says "Ask your assistant" instead of "Ask Claude".
- `examples/demo-shop-code-map.html` was rebuilt with the current page template (same data), including the
  later endpoint filter and home view changes.
- The README was reorganised: a quick start, a complete table of contents, one copy of each screenshot, and
  wording checked against the current scripts and skills.
- The README opens with a banner and a 30-second animated click-through of the demo map, and has a new
  "What the mentor does" section with an example answer. The images and the scripts that make them are in
  `docs/images/`.
- Re-scans are faster: on macrozheng/mall a re-scan with no changes went from 2.8 s to 0.6 s.
- Large projects scan faster (same output): aspect matching, picking between classes with the same name,
  linking message sends to listeners and removing annotations while parsing no longer compare everything
  with everything. On a 7,350-file test project a first scan went from 4.0 s to 3.0 s and a re-scan from
  3.0 s to 1.8 s. The map page's home view groups classes by module once (650 ms to 290 ms there).

- The mentor skill: checks for plain Spring MVC apps with XML configuration, finds every example in the
  project by searching (never a guessed file or line), uses the code map's `describe.py` instead of reading
  `data.json`, keeps practice on a separate branch, knows more beginner errors (component scan misses,
  Whitelabel 404, 415, endless JSON from linked entities), reads the learning log first and answers in the
  user's language. Both skills' descriptions now say when to use them.
- The code-map SKILL.md explains `$SKILL`, `--snippet-lines`, matching `--scope` for `pending` and
  `apply`, and gives a tested `.gitignore` for teams that share descriptions and flows.

### Fixed
- Files saved with a UTF-8 byte order mark (common with Windows editors) lost their package, so the class
  was put in the default package. Files in Windows-1252 / Latin-1 had accented letters replaced by `?` in
  Javadoc and code. Both are read correctly now. (Parser version 11.)
- Renaming a function or moving a class to another package lost its description. `describe.py pending` now
  offers the old one as `previousId` / `previousDescription` when exactly one earlier item fits.
- The JSON files in `.project-map/` were written readable by their owner only (0600), which also made a
  shared `descriptions.json` private. They keep their permissions now.
- `@RequestMapping(method = {GET, POST})` showed only the first verb; every verb is listed now, and a Feign
  client links to a controller that accepts any of its verbs. (Parser version 10.)
- `build.py` silently built a page without descriptions or flows when `descriptions.json` or `flows.json`
  had a JSON error. It now stops, names the file and the place of the error, and keeps the previous page.
  `describe.py apply` names a broken `answers.json` the same way and lists answers it skipped as empty.
- The Java version was not found in Gradle Kotlin builds that set `languageVersion = JavaLanguageVersion.of(21)`,
  in `options.release = 17`, or in the Maven compiler plugin's `<release>`.
- The parse cache was saved with a different key than it was read with, so every scan re-parsed every file.
- `@RequestMapping(path = "/x")` and `@RequestMapping(value = "/x")` on a class were ignored, and
  `produces = ...` could be taken as the path.
- Endpoint paths given as constants (`@GetMapping(Paths.ORDERS)`) showed as `/`.
- Overloaded methods whose parameters have the same simple type names overwrote each other; the second now
  gets an `@<line>` suffix in its id.
- A scan with no changes printed the previous scan's change summary.
- `describe.py apply --file my-answers.json` deleted that file. Only the default `.project-map/answers.json`
  is removed now.
- Packages named like build folders (`com.acme.build`, `.out`, `.bin`, `.target`, `.dist`) were skipped, so
  their classes were missing from the map.
- The parse cache ignored the scanner version, so after an upgrade unchanged files kept their old parse. A
  file the parser failed on was cached as empty and stayed missing until it was edited. (Parser version 7:
  the cache is rebuilt once.)
- `describe.py apply` replaced an unreadable `descriptions.json` (for example after a git merge conflict)
  with only the new batch. It now stops and says which file to fix.
- `int a, b;` recorded only `b`, with the type `int a,`. Every field of a declaration is read now.
- With `--base-package com.acme.shop`, classes in `com.acme.shopping` went to a module called "Ping".
- `execution(@Audited * *(..))` matched every method instead of only `@Audited` ones.
- A call such as `save()` to a `@Transactional` method inherited from a superclass was not flagged as
  bypassing Spring's proxy.
- A parameter or local variable could be resolved to the value of an unrelated instance field with the
  same name in another class (for example a `topic` parameter shown as an unrelated topic).
- YAML values with `#` inside quotes were cut at the `#`, and `key: value` lines inside multi-line (`|`)
  text were read as configuration.
- The map page escapes `<!--` in the embedded data, so code containing it cannot break the page's script.
- Parameter annotations (`@PathVariable`, `@RequestBody`, `@Valid`, ...) were listed as annotations of the
  method. (Parser version 8: the cache is rebuilt once.)
- A class annotated with an array argument, such as `@MapperScan({"a", "b"})`, lost that annotation and every
  one before it (often `@Configuration`), so it could be placed in the wrong layer and module.
- A type name declared as a nested class in several classes (`Criteria` in generated `*Example` classes) could
  resolve to another class's nested type instead of the one in the class itself.
- `@GetMapping({"/a", "/b"})` showed only `/a`; every path is shown now, joined by ", ".
- Nested placeholders such as `${a:${b:x}}` were cut at the first `}`, and properties whose value is itself a
  placeholder were shown unresolved.
- The map page ignored cron's seconds field, so `*/10 0 2 * * *` read "every day at 02:00".
- `@Scheduled(cron = "${app.cron}")` showed the placeholder instead of its value, and
  `@Scheduled(fixedRate = 5, timeUnit = TimeUnit.SECONDS)` was read as 5 milliseconds.
- `if (record instanceof Order order)` was read as the declaration of a nested type named `instanceof`, which
  then showed on the map as a class. (Parser version 9: the cache is rebuilt once.)
- `execution(* com.acme..*(..))`, with `..` right before the method name, matched nothing. It now matches
  every method in `com.acme` and below, as AspectJ does (checked against AspectJ's own matcher).
- `super.save()` to a `@Transactional` method, and calls to an inherited method wrapped by an aspect, were not
  flagged as bypassing Spring's proxy, while a call on another field of the same class was flagged as one.
- `--beans` ignored nested bean classes, which Actuator writes as `Outer$Inner`.
- Javadoc `{@code List<Order>}` lost its `<Order>`, and HTML entities such as `&lt;` stayed encoded.
- Two files declaring a class with the same full name (for example two services both with
  `com.acme.config.WebConfig`) silently kept only one. The scan now warns and points to `--exclude`.
- A hand-edited `descriptions.json` (`"id": "text"`) or `flows.json` with a missing id, title or step text, or
  steps written as plain ids, stopped `build.py` or `describe.py` with an error, or gave a flow that could not
  be started.
- Map page: a function whose name starts with `_` blanked the view; a short getter that is an API or calls
  other code (`GET /orders/{id}` as `getOrder`) was folded away with plain getters and missing from search;
  opening a folded getter selected a hidden card; in a module view, a class of another module that both calls
  and is called by the module had all its arrows drawn to one copy; removed classes were not counted in
  "changes since the previous scan" (which also said "1 changes"); and searching "order service" could list
  OrderController above OrderService.
- A Feign client with `url = "${warehouse.url}"` showed the raw placeholder as its target, and a client with
  both `name` and `url` was not linked to the project service of that name.
- `describe.py trace` listed a shared helper's calls again every time it was reached, so a project of 42
  functions gave about 56,000 lines. Each function's calls are now listed once.

### Added
- Calls made on the result of another call (`orders.load(id).total()`) are recorded and followed while each
  call returns a project class. On macrozheng/mall this adds about 190 links, mostly
  `example.createCriteria().andXxx(...)` in MyBatis services.
- Unit tests, golden-output tests on the demo shop and a fixture project of parser edge cases, and a CI
  workflow running them on Python 3.8 and 3.13 with ruff and mypy.
- A browser test of the map page (Playwright, run in CI): every view of three built maps, a check that every
  arrow joins two visible cards, and the main interactions driven by clicks and keys: search, the API filter,
  module, class and function navigation with breadcrumbs, callers and callees, the APIs page, trace
  expansion, guided flows, the What changed page and the glossary.
- `CONTRIBUTING.md` and this changelog.

## 2026-12-07

- First public version: the `spring-boot-code-map` and `spring-boot-mentor` skills, the demo shop and its map.
- Runtime wiring in the code map: Kafka, JMS and RabbitMQ sends linked to listeners, Spring events, bean
  selection with `@Qualifier`, `@Primary` and Actuator beans, AOP advice, and same-class calls that bypass
  Spring's proxy.

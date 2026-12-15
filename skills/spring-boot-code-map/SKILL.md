---
name: spring-boot-code-map
description: Build or update a clickable offline HTML map of a Spring Boot / Java codebase - modules, classes, every function, who calls what, APIs, jobs, Kafka, plain-English descriptions. Use when the user wants to understand or get onboarded to a Java/Spring codebase, find where a feature lives, trace an API or job end to end, plan a user story, or refresh the map after code changes.
license: Apache-2.0
---

# Spring Boot Code Map

Turns a Spring Boot (Java) codebase into **one offline HTML page** that someone who does not know the code can click through:

**Whole system → module → class → single function → everything it calls (and who calls it) → full flow trace**, with a short plain-English description on every box, plus pages for all APIs/jobs, guided business flows and "what changed since last time".

Running the skill again **updates** the same page: only changed files are re-parsed and only new or changed functions get new descriptions.

## Ground rules

- **Local only.** The three scripts use the Python standard library, make no network calls and write only to `<project>/.project-map/`. The HTML page loads nothing from the internet.
- **Never modify the project's source code.** Read it, never edit, format or "fix" it.
- Descriptions are written by you, the assistant, from the code. They are stored in `.project-map/descriptions.json` on the user's machine.
- `$SKILL` below means the folder that holds this SKILL.md; the scripts are in `$SKILL/scripts/`. Use `python3` (on Windows: `python` or `py`). Python 3.8+ is enough. Run the scripts from any folder: they take the project root as an argument.

## Files it keeps in `<project>/.project-map/`

| File | What it is |
|---|---|
| `data.json` | Scan result: classes, functions, calls, APIs, triggers, changes |
| `cache.json` | Per-file parse cache (makes re-runs fast) |
| `descriptions.json` | Plain-English descriptions + the code hash each was written for |
| `flows.json` | Guided business flows (written by you) |
| `history.json` | One line per scan that found changes |
| `project-map.html` | **The page the user opens** |

## Workflow (first run and every update are the same steps)

### 1. Find the project root
The folder containing the root `pom.xml` / `build.gradle` (or the repo root holding several services). If the user's folder holds several unrelated repos, ask which one. Multi-module builds and several microservices in one repo are handled automatically.

### 2. Scan
```bash
python3 $SKILL/scripts/scan.py <root>
```
Options: `--exclude generated,legacy-batch` (skip every file whose path contains one of these texts, e.g. generated code; use specific names, since `api` would also skip `rapid-pay/...`), `--group-by package|name` (override how modules are formed), `--base-package com.acme`, `--no-snippets` (don't embed code in the page), `--snippet-lines 80` (longest code shown per function), `--include-tests`, `--beans beans.json` (see below).

**Optional runtime help for tricky wiring:** if the user can run the app locally with Actuator's beans endpoint exposed, `curl localhost:8080/actuator/beans > beans.json` and pass `--beans beans.json`. The scanner then uses the real bean dependencies to decide which implementation is injected where (useful with profiles and `@ConditionalOn...`). Only suggest this when the map shows many "one of N implementations" calls; never start the app yourself without asking.

Read the printed summary to the user in one or two lines (classes, functions, APIs, modules, Spring Boot/Java version, and on re-runs what changed). If a large share of classes is generated code (MyBatis generator, OpenAPI, protobuf), suggest re-running with `--exclude`. If the scan warns that classes have the same full name in more than one file (often an old copy of a service or module), tell the user which copy is shown and offer to re-run with `--exclude` for the other one.

### 3. Write descriptions (the batch loop)
```bash
python3 $SKILL/scripts/describe.py status <root>
python3 $SKILL/scripts/describe.py pending <root> --limit 40      # writes .project-map/pending.json
#   -> read pending.json, write .project-map/answers.json  {"<id>": "description", ...}
python3 $SKILL/scripts/describe.py apply <root>                   # saves them, deletes answers.json
```
Repeat `pending` → write answers → `apply` until nothing is pending. `answers.json` must be valid JSON (escape quotes inside descriptions); `apply` stops and names the error otherwise, and reports ids it did not know or descriptions that were empty. If a batch is too long to read comfortably (functions with long code), use a smaller `--limit` such as 15. Each item in `pending.json` carries what you need (signature, annotations, API path, trigger, what it calls, outside calls, javadoc, the code). Use the item's exact `id` as the key. Items marked with `previousDescription` were described before but their code changed: rewrite them so they match the new code. If the item also has `previousId`, it is probably that function or class renamed or moved; reuse the old text if it still fits the code, otherwise write a new one.

Order is automatic: classes and functions first (entry points first), then modules (they include the class descriptions), then the one-paragraph app overview (`"app"`).

**Scope.** Default `--scope core` = every class, plus functions of controllers, services, listeners, jobs, clients, filters, error handlers and components (skipping tiny private helpers and plain getters/setters). Everything else gets an automatic summary in the page from its name and Javadoc. `--scope all` also covers repositories' custom queries, mappers, config and all private helpers; pass the same `--scope` to `pending` and `apply` so the remaining count matches.

**Big codebases.** If `status` shows more than ~600 pending items on a first run, tell the user the number and ask: describe everything now, or only entry points + services now and the rest later ("continue the code map descriptions")? Whichever they choose, build the page (step 5) after the first few batches so they can start using it, and rebuild at the end.

**How to write a description** (this is what the user reads instead of code):
- 1–2 sentences, at most ~40 words, plain business language. Say **what it does and why**, not how the Java works.
- Mention side effects a reader must know: saves/deletes in the database, sends Kafka/JMS messages (name the topic), calls an outside API (name it), sends email, runs in a transaction, needs a role, throws when something is missing.
- Use names from the code where they help ("the order-events topic", "Razorpay"), not class jargon ("autowired bean", "DTO mapping via stream").
- Classes: their role in the business. Modules: what area of the business they cover. App: what the whole system does for whom, in 2–4 sentences.
- Don't invent behaviour the code doesn't show. If the code is unclear, say what it visibly does.
- Write in the language the user writes to you in.

Good: `"Cancels an order: refunds it if already paid, returns the items to stock, marks it CANCELLED and posts an 'order cancelled' message to Kafka."`
Bad: `"This method calls getOrder, then paymentService.refund, then inventoryService.release and orderRepository.save."`

### 4. Business flows (first run, and when asked)
Flows are guided walkthroughs (Next/Back) of the journeys that matter most.
```bash
python3 $SKILL/scripts/describe.py endpoints <root>            # all APIs, jobs, listeners
python3 $SKILL/scripts/describe.py trace <root> "OrderController#placeOrder" --depth 5
```
Pick the 3–8 most important journeys (main create/submit APIs, key jobs and listeners, anything crossing services). For each, follow the trace and keep the 5–12 steps a newcomer needs, skipping trivial ones. Write `.project-map/flows.json`:
```json
[{"id": "place-order", "title": "Customer places an order", "summary": "From 'Place order' to confirmation email",
  "steps": [{"m": "<exact function id>", "text": "What happens at this step, in plain words."}]}]
```
Use exact function ids from the trace or `endpoints` output for `m`. On every run, `build.py` names flows with steps whose function no longer exists (or no steps). Fix those flows, and add a flow if an important new API or job appeared. Keep existing flows otherwise.

### 5. Build the page
```bash
python3 $SKILL/scripts/build.py <root> [--title "Readable app name"]
```
If `build.py` stops because `flows.json` or `descriptions.json` is not valid JSON, fix that file (the error names the line) and build again; the previous page is left as it was.

Tell the user where `project-map.html` is and that they can open it by double-clicking (any browser, works offline). On the first run, suggest adding `.project-map/` to `.gitignore` (ask before editing it). If the team wants to share descriptions and flows, ignore the folder's other files instead:
```gitignore
.project-map/*
!.project-map/descriptions.json
!.project-map/flows.json
```

### 6. Finish
Report briefly: what was scanned, how many descriptions were written or updated, flows added, anything left pending, and the path to the page. On updates, lead with what changed (new / changed / removed functions).

## Updating later
Same commands. `scan.py` re-parses only changed files and records the change set, `describe.py pending` returns only new or changed items, and `build.py` regenerates the page. Descriptions whose code changed are flagged "may be out of date" in the page until they are rewritten.

## Helping with a user story
When the user describes a story or asks "where would I change X", use the map data instead of reading the whole repo:
1. Search `descriptions.json` and `describe.py endpoints` output for the business words in the story.
2. `describe.py trace` the matching APIs, jobs or listeners.
3. Answer with the flow in plain words, then the functions likely to change (`Class.function()`, file:line), similar existing features to copy, and risks (transactions, Kafka consumers, other services calling it). Point to the page location, e.g. `project-map.html#/t/<url-encoded function id>` or `#/c/<class id>/<function id>`.

## What the scanner understands (and its limits)
- Spring stereotypes and naming: controllers, services, JPA/Mongo/MyBatis repositories (Spring Data queries like `findByStatusAndCreatedAtBefore` are explained automatically), Feign clients (linked to the matching API in another service of the same repo), `@Scheduled`, filters, `@ControllerAdvice`, entities, DTOs, Lombok classes.
- **Which implementation is called:** a single implementation is followed automatically; with several, it uses `@Qualifier`, `@Resource`/`@Named`, the field name as bean name, `@Primary`, and actuator beans (`--beans`). If it still can't tell, the call is linked to every implementation and marked "one of N implementations". `@Bean` factory methods are recorded as how a class gets created.
- **Messaging and events:** `KafkaTemplate.send`, JMS and RabbitMQ sends are linked to the matching `@KafkaListener`/`@JmsListener`/`@RabbitListener`, resolving topic names written as literals, String constants (`Topics.ORDERS`), `@Value` fields and `${...}` placeholders from `application*.yml/properties`. `publishEvent(new X(...))` is linked to `@EventListener`/`@TransactionalEventListener`/`ApplicationListener` methods for `X` or its parent classes.
- **Proxies and AOP:** `@Aspect` advice (`@Around`, `@Before`, `@After...`) is matched to the functions it wraps for `execution(...)`, `within(...)`, `@annotation(...)`, `@within/@target`, `bean(...)`, named `@Pointcut`s and `&&`/`||`. Calls from inside the same class to a `@Transactional`/`@Async`/`@Cacheable`/... or aspect-wrapped function are flagged, because Spring's proxy is bypassed there. When describing such functions, mention this if it matters.
- Outside calls via `RestTemplate`, `WebClient`, `JdbcTemplate`, `JavaMailSender`, Redis, Mongo, AWS SDK, etc.
- Limits: Java only (not Kotlin/Groovy). Not linked: reflection and `getBean(...)`, strategy maps chosen at runtime, lambdas stored in variables, topic names computed at runtime, pointcuts using `args`/`this`/`target` only, profile/`@ConditionalOn...` choices (unless `--beans` is used), and calls on the result of a call that returns `Optional`, a collection, a stream or another non-project type (`repo.findById(id).orElseThrow().getName()`). Say so if the user asks why a call is missing. Line numbers come from the scanned version of each file.

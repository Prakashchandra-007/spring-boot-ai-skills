# Spring Boot AI Skills

Two skills for developers who join a large or old Spring Boot project: one draws a map of the code, the other teaches Spring Boot using that code.

They are [Agent Skills](https://agentskills.io) for AI coding assistants (Claude Code, GitHub Copilot agent mode, and other tools that support `SKILL.md` skills):

| Skill | What it does |
|---|---|
| **[spring-boot-code-map](skills/spring-boot-code-map)** | Scans a Java/Spring Boot project and builds one offline HTML page you can click through: modules, classes, every function, who calls it, what it calls and the full flow, with a plain-English description on every box. Running it again re-parses only changed files and lists what changed. |
| **[spring-boot-mentor](skills/spring-boot-mentor)** | Teaches Spring Boot with examples from your own project: explains annotations and errors, gives short lessons and practice tasks, quizzes you, and keeps a learning log. |

![System map](docs/screenshots/01-system-map.png)

> **Try it without installing anything:** download [`examples/demo-shop-code-map.html`](examples/demo-shop-code-map.html) and open it in your browser. It's the map generated for the small demo project in [`examples/demo-shop`](examples/demo-shop).

---

## Contents
- [What the code map looks like](#what-the-code-map-looks-like)
- [Install](#install)
- [How to use](#how-to-use)
- [Privacy: what stays on your machine](#privacy-what-stays-on-your-machine)
- [Run the scripts without AI](#run-the-scripts-without-ai)
- [What it understands and its limits](#what-it-understands-and-its-limits)
- [FAQ](#faq)

---

## What the code map looks like

### 1. The whole system at a glance
Each box is a business area (module). Arrows mean "uses". Hover to see dependencies, click to open. Orange **changed** labels show what changed since the last scan.

![System map](docs/screenshots/01-system-map.png)

### 2. Inside a module
Classes laid out by role: **entry points** (APIs, timer jobs, message listeners) → **business logic** → **data & connectors** → **data shapes**. Dashed boxes are classes from other modules this one talks to.

![Module view](docs/screenshots/02-module-view.png)

### 3. Function level: follow every call
Pick a function and see **who calls it** (left), **what it calls in code order** (right), and what *those* call. Everything is clickable, so you can walk through the code without opening files. The side panel explains the function, its API URL or schedule, special annotations like `@Transactional`, and lets you open it in VS Code / IntelliJ.

![Function view](docs/screenshots/03-function-view.png)

### 4. Trace a full flow
"Trace the full flow" shows everything a function sets in motion as an expandable tree: database calls, Kafka messages, outside APIs and, in microservices, **calls into other services** through Feign clients.

![Flow trace](docs/screenshots/04-flow-trace.png)

### 5. Every API, job and outside connection
One page with every endpoint, every `@Scheduled` job and message listener (with "every day at 02:00" style schedules), and every call to an outside system.

![APIs and jobs](docs/screenshots/05-apis-and-jobs.png)

### 6. Guided business flows
Step-by-step walkthroughs of the most important journeys ("Customer places an order"). Each step jumps to the real function on the map.

![Guided flow](docs/screenshots/06-guided-flow.png)

### 7. What changed since last time
Run the skill again after pulling new code: new, changed and removed classes and functions are listed and highlighted on the map.

| What changed page | A changed function, with its code |
|---|---|
| ![What changed](docs/screenshots/07-what-changed.png) | ![Changed function](docs/screenshots/08-changed-function-with-code.png) |

### 8. Runtime wiring: Kafka, events, aspects, and the proxy trap
Static call graphs usually break at runtime wiring, so the map follows the common cases:
- **Kafka / JMS / RabbitMQ:** a `send` is linked to the listener for that topic, even when the topic name comes from a constant or `${...}` in `application.yml`.
- **Spring events:** `publishEvent(...)` is linked to the matching `@EventListener`.
- **Multiple implementations:** `@Qualifier`, `@Primary` and bean names pick the right one, and `@Bean` factory methods are shown as how a class gets created.
- **Aspects:** `@Around`/`@Before`/... advice is matched to the functions it wraps.
- **The proxy trap:** a call from inside the same class to a `@Transactional` (or aspect-wrapped) function is flagged, because Spring's proxy is bypassed and the annotation silently does nothing there.

| Aspects + "proxy bypassed" warning | Kafka and Spring event links in a flow |
|---|---|
| ![Aspects and proxy warning](docs/screenshots/10-aspects-and-proxy-warning.png) | ![Kafka and event links](docs/screenshots/11-kafka-and-event-links.png) |

### 9. Search everything
Search class names, function names, API paths and descriptions (press `/`).

![Search](docs/screenshots/09-search.png)

---

## Install

Requirements: **Python 3.8+** (standard library only, no `pip install`), and an AI coding assistant that supports Agent Skills.

### Claude Code
```bash
git clone https://github.com/Prakashchandra-007/spring-boot-ai-skills.git

# for all your projects
mkdir -p ~/.claude/skills
cp -r spring-boot-ai-skills/skills/* ~/.claude/skills/

# ...or only for one project (run inside that project)
mkdir -p .claude/skills
cp -r /path/to/spring-boot-ai-skills/skills/* .claude/skills/
```

### GitHub Copilot (VS Code agent mode, Visual Studio, Copilot CLI)
```bash
# for all your projects
mkdir -p ~/.copilot/skills
cp -r spring-boot-ai-skills/skills/* ~/.copilot/skills/

# ...or only for one project
mkdir -p .github/skills
cp -r /path/to/spring-boot-ai-skills/skills/* .github/skills/
```
Then open Copilot Chat in **Agent** mode. (Copilot also picks up skills in `.claude/skills`.) Allow it to run the Python commands when it asks.

### Claude app / other tools
Zip a skill folder (e.g. `skills/spring-boot-code-map`) and upload it wherever your tool accepts skills, or copy it into the skills folder your agent reads. Any agent that supports the [Agent Skills standard](https://agentskills.io) can use these folders as-is.

> **Windows:** use `python` or `py` instead of `python3`, and `%USERPROFILE%\.claude\skills` (or `.copilot\skills`) instead of `~/...`.

---

## How to use

Open your assistant **inside your Spring Boot project** and just ask in plain words.

### Code map
| You say | What happens |
|---|---|
| "Create the code map for this project" | Scans the code, writes descriptions, adds guided flows, builds `.project-map/project-map.html` |
| "Update the code map" | Re-scans only changed files, describes only new/changed functions, rebuilds the page, tells you what changed |
| "Continue the code map descriptions" | For big projects: describes the next batch of functions |
| "Add a flow for refunds to the code map" | Adds a guided walkthrough |
| "Which code does this user story touch? …" | Uses the map to show the flow, the functions you'll likely change, similar code to copy, and risks |

Then open **`.project-map/project-map.html`** in any browser (double-click it, no server needed).

**Tip:** add `.project-map/` to your `.gitignore`. Teams that want to share the descriptions can commit `.project-map/descriptions.json` and `.project-map/flows.json`.

### Mentor
| You say | What happens |
|---|---|
| "What is `@Transactional` and why is it used here?" | Explanation in simple words, with where *your* project uses it, what Spring does behind the scenes, and common mistakes |
| "Teach me something" / "What should I learn next?" | A short lesson from the roadmap + a small practice task in your codebase |
| "Let me try, give me an exercise" | A real task with hints (not the answer), then a friendly review of your code |
| *paste a stack trace* | The line that matters, what it means, the likely cause in your code, the fix |
| "Quiz me" | 5 questions built from your own project |

While you work on a story, the mentor adds 2-3 short "Learning notes" about the Spring concepts you're touching. Your progress goes in `~/spring-boot-learning/learning-log.md` (outside the company repo).

### A good daily workflow
1. Pick a user story.
2. Search the map for the feature, then **trace** the related API or job.
3. Check **who calls** anything you plan to change.
4. Implement with your assistant, using small steps. Ask the mentor about anything you don't understand.
5. Run **"update the code map"** so it reflects your changes.

---

## Privacy: what stays on your machine

- The scripts (`scan.py`, `describe.py`, `build.py`) use only the Python standard library, **make no network calls**, and write only to `<your project>/.project-map/`.
- The generated HTML page is fully self-contained: **no CDN, no tracking, works offline**.
- **Descriptions are written by your AI assistant**, which reads your code to do so, the same way it reads code when you ask it anything else. Check that your company allows that assistant on your codebase. If it doesn't, you can still [run the scripts without AI](#run-the-scripts-without-ai).
- The skills **never modify your source code**.

---

## Run the scripts without AI

The map works without any AI. Functions then show automatic summaries built from names, Javadoc and Spring Data query names.

```bash
S=/path/to/spring-boot-ai-skills/skills/spring-boot-code-map/scripts
python3 $S/scan.py  /path/to/your-project            # add --exclude generated,legacy to skip folders
python3 $S/build.py /path/to/your-project --title "My App"
# open /path/to/your-project/.project-map/project-map.html
```

Optional: if you can run the app locally with Actuator, export the real bean wiring and pass it in. The map then knows exactly which implementation is injected where (handy with profiles and `@ConditionalOn...`):
```bash
curl localhost:8080/actuator/beans > beans.json     # needs management.endpoints.web.exposure.include=beans
python3 $S/scan.py /path/to/your-project --beans beans.json
```

Useful helpers:
```bash
python3 $S/describe.py status    <project>            # how many descriptions are missing / out of date
python3 $S/describe.py endpoints <project>            # all APIs, jobs and listeners
python3 $S/describe.py trace     <project> "OrderController#placeOrder" --depth 5
```

**Try it on the demo:**
```bash
python3 $S/scan.py examples/demo-shop && python3 $S/build.py examples/demo-shop --title "Demo Shop"
```

---

## What it understands and its limits

**Understands:**
- Controllers and endpoints (`@GetMapping`, `@RequestMapping(method=…)`, class-level paths)
- Services and interfaces: a single implementation is followed automatically; with several, `@Qualifier`, `@Resource`/`@Named`, bean name = field name, `@Primary` and (optionally) Actuator `/beans` pick the right one, otherwise all are shown as "one of N implementations"
- `@Bean` factory methods (shown as how a class is created)
- Kafka / JMS / RabbitMQ sends linked to their listeners (topic names from literals, constants, `@Value` fields and `${...}` placeholders in `application*.yml/properties`)
- `publishEvent(...)` linked to `@EventListener` / `@TransactionalEventListener` / `ApplicationListener`
- `@Aspect` advice matched to the functions it wraps (`execution`, `within`, `@annotation`, `@within`, `bean`, named pointcuts, `&&`/`||`)
- Same-class calls that bypass Spring's proxy (`@Transactional`, `@Async`, `@Cacheable`, aspects…) flagged as warnings
- JPA / Mongo / MyBatis repositories, with Spring Data query names explained in plain English
- `@Scheduled` jobs and message/event listeners
- Feign clients, linked to the matching API in another service of the same repo
- `KafkaTemplate`, `RestTemplate`, `WebClient`, `JdbcTemplate`, `JavaMailSender`, Redis, Mongo and AWS SDK calls
- Entities, DTOs, Lombok classes, filters, `@ControllerAdvice`
- Multi-module Maven/Gradle builds and several microservices in one repo
- Apps organised by feature *or* by layer (`controller/`, `service/`…)

**Tested on:** the included demo (Kafka with `${...}` topics, Spring events, `@Qualifier`/`@Primary`, `@Bean`, an audit aspect and a self-invocation trap) and a fixture project in [`tests/fixtures`](skills/spring-boot-code-map/tests/fixtures) built from parser edge cases, both checked by golden-output tests in CI. Also run by hand on [spring-petclinic](https://github.com/spring-projects/spring-petclinic), [sqshq/piggymetrics](https://github.com/sqshq/piggymetrics) (9 microservices, Feign calls traced across services), [elunez/eladmin](https://github.com/elunez/eladmin), [jhipster-sample-app](https://github.com/jhipster/jhipster-sample-app), [macrozheng/mall](https://github.com/macrozheng/mall) and [mall-swarm](https://github.com/macrozheng/mall-swarm). On mall (750 classes, 14k functions, 7 build modules) the first scan takes about 2 seconds and a re-scan with no changes under 1 second.

**Limits:**
- Java only (not Kotlin/Groovy).
- Calls chained on the result of another call (`repo.findById(id).orElseThrow()`) are not recorded, and only the first path of `@GetMapping({"/a", "/b"})` is used.
- It's a fast text-based parser, not a compiler. Not linked: reflection and `getBean(...)`, strategy maps or factories chosen at runtime, lambdas stored in variables, topic names built at runtime, pointcuts that only use `args`/`this`/`target`, and profile/`@ConditionalOn...` choices (unless you pass Actuator's `--beans`). Where it can't decide between implementations, it shows all of them and says so, instead of guessing silently.
- The code shown in the page is capped at 80 lines per function (`--snippet-lines` to change, `--no-snippets` to leave code out).

---

## FAQ

**Does it work with old Spring Boot 1.x/2.x projects?**
Yes. It reads source code, not the runtime, and it flags `javax.*` vs `jakarta.*` so you know which era you're in.

**How long does the first run take on a big project?**
Scanning takes seconds. Writing descriptions takes longer because the AI reads the code. It does entry points and services first, so the page is useful early, and asks you before describing thousands of functions. Updates afterwards only touch what changed.

**Can my whole team use one map?**
Yes. Commit `descriptions.json` and `flows.json`, and anyone can run `scan.py` + `build.py` to get the same page.

**Does it change my code?**
No. Both skills are read-only for your project. Your assistant only changes code when you ask it to.

---

## Repository layout
```
skills/
  spring-boot-code-map/
    SKILL.md              instructions the assistant follows
    scripts/              scan.py, describe.py, build.py (command lines) and the code_map/ package
    assets/viewer.html    the page template
    tests/                unit tests, golden-output tests and fixture projects
  spring-boot-mentor/     SKILL.md
examples/
  demo-shop/              small fictional Spring Boot shop to try it on
  demo-shop-code-map.html the generated map (open in a browser)
docs/screenshots/
```

## Contributing
Issues and pull requests are welcome, especially parser edge cases from real codebases. See [CONTRIBUTING.md](CONTRIBUTING.md) for how to run the tests and what a good bug report contains. Changes are listed in [CHANGELOG.md](CHANGELOG.md).

## License
[MIT](LICENSE) © 2026 Prakash ([@Prakashchandra-007](https://github.com/Prakashchandra-007))

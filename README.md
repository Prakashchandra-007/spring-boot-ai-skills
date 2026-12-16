# Spring Boot AI Skills

![Spring Boot AI Skills: understand a big Spring Boot codebase in minutes](docs/images/hero.png)

[![License: Apache 2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
[![Python 3.8+](https://img.shields.io/badge/Python-3.8%2B-3776AB.svg)](#quick-start)
[![No dependencies](https://img.shields.io/badge/dependencies-none-brightgreen.svg)](#privacy-what-stays-on-your-machine)
[![Works offline](https://img.shields.io/badge/works-offline-6db33f.svg)](#privacy-what-stays-on-your-machine)

Created by **Prakash Chandra Muduli** ([@Prakashchandra-007](https://github.com/Prakashchandra-007)).

Two [Agent Skills](https://agentskills.io) for developers who join a large or old Spring Boot project: one draws a map of the code, the other teaches Spring Boot using that code.

They work with AI coding assistants that support `SKILL.md` skills, such as Claude Code and GitHub Copilot agent mode.

| Skill | What it does |
|---|---|
| **[spring-boot-code-map](skills/spring-boot-code-map)** | Scans a Java / Spring Boot project and builds one offline HTML page you can click through: modules, classes, every function, who calls it, what it calls and the full flow, with a plain-English description on every box. Running it again re-parses only the files that changed and lists what is new. |
| **[spring-boot-mentor](skills/spring-boot-mentor)** | Teaches Spring Boot with examples from your own project: explains annotations and errors, gives short lessons and practice tasks, reviews your code, quizzes you, and keeps a learning log. |

![A 30-second click-through of the code map: system, module, function, full flow, APIs, search and what changed](docs/images/demo.gif)

**Try it without installing anything:** download [`examples/demo-shop-code-map.html`](examples/demo-shop-code-map.html) and open it in a browser. It is the map built for the small demo project in [`examples/demo-shop`](examples/demo-shop).

## Contents

- [Quick start](#quick-start)
- [What the code map shows](#what-the-code-map-shows)
- [What the mentor does](#what-the-mentor-does)
- [Install](#install)
- [How to use](#how-to-use)
- [Privacy: what stays on your machine](#privacy-what-stays-on-your-machine)
- [Run the scripts without AI](#run-the-scripts-without-ai)
- [What it understands, and its limits](#what-it-understands-and-its-limits)
- [FAQ](#faq)
- [Repository layout](#repository-layout)
- [Contributing](#contributing)
- [Support the project](#support-the-project)
- [License and how to credit](#license-and-how-to-credit)

## Quick start

You need Python 3.8 or later (standard library only, nothing to `pip install`) and an assistant that supports Agent Skills.

```bash
git clone https://github.com/Prakashchandra-007/spring-boot-ai-skills.git
mkdir -p ~/.claude/skills
cp -r spring-boot-ai-skills/skills/* ~/.claude/skills/
```

Open your assistant inside your Spring Boot project and ask: *"Create the code map for this project"*. When it finishes, open `.project-map/project-map.html` in any browser.

[Install](#install) covers GitHub Copilot, per-project installs and Windows.

## What the code map shows

### 1. The whole system at a glance

![The system map of the demo shop](docs/screenshots/01-system-map.png)

Each box is a business area (module). Arrows mean "uses". Hover a box to see its dependencies and click it to open the module. Orange **changed** labels mark what changed since the last scan.

### 2. Inside a module

Classes are laid out by role, from left to right: **entry points** (APIs, scheduled jobs, message listeners), **business logic**, **data and connectors**, and **data shapes**. Dashed boxes are classes from other modules that this one talks to.

![Module view](docs/screenshots/02-module-view.png)

### 3. One function and every call around it

Pick a function to see **who calls it** (left) and **what it calls, in code order** (right), and what those call in turn. Everything is clickable, so you can walk through the code without opening files. The side panel describes the function, shows its API path or schedule and annotations such as `@Transactional`, and opens it in VS Code or IntelliJ.

![Function view](docs/screenshots/03-function-view.png)

### 4. Trace a full flow

**Trace the full flow** shows everything a function sets in motion as an expandable tree: database calls, Kafka messages, outside APIs and, in microservices, calls into other services through Feign clients.

![Flow trace](docs/screenshots/04-flow-trace.png)

### 5. Every API, job and outside connection

One page lists every endpoint, every `@Scheduled` job and message listener (with schedules in words, such as "every day at 02:00") and every call to an outside system.

![APIs and jobs](docs/screenshots/05-apis-and-jobs.png)

### 6. Guided business flows

Step-by-step walkthroughs of the journeys that matter most, such as "Customer places an order". Each step jumps to the real function on the map.

![Guided flow](docs/screenshots/06-guided-flow.png)

### 7. What changed since last time

Run the skill again after pulling new code: new, changed and removed classes and functions are listed on their own page and highlighted on the map.

| What changed | A changed function, with its code |
|---|---|
| ![What changed](docs/screenshots/07-what-changed.png) | ![Changed function](docs/screenshots/08-changed-function-with-code.png) |

### 8. Runtime wiring: messages, events, aspects and the proxy trap

Static call graphs usually stop where Spring wires things together at runtime. The map follows the common cases:

- **Kafka, JMS and RabbitMQ:** a send is linked to the listener for that topic, even when the topic name comes from a constant or a `${...}` value in `application.yml`.
- **Spring events:** `publishEvent(...)` is linked to the matching `@EventListener`.
- **Several implementations of an interface:** `@Qualifier`, `@Primary` and bean names pick the right one, and `@Bean` factory methods are shown as the way a class gets created.
- **Aspects:** `@Around`, `@Before` and other advice is matched to the functions it wraps.
- **The proxy trap:** a call from inside the same class to a `@Transactional` (or aspect-wrapped) function is flagged, because it bypasses Spring's proxy and the annotation does nothing there.

| Aspects and a "proxy bypassed" warning | Kafka and Spring event links in a flow |
|---|---|
| ![Aspects and proxy warning](docs/screenshots/10-aspects-and-proxy-warning.png) | ![Kafka and event links](docs/screenshots/11-kafka-and-event-links.png) |

### 9. Search

Search class names, function names, API paths and descriptions. Press `/` to jump to the search box.

![Search](docs/screenshots/09-search.png)

## What the mentor does

Ask about an annotation, an error or a piece of your project, and the mentor answers with your own code: what it is, where your project uses it (file and line), how Spring handles it, what to watch out for, and what to learn next. It can also give short lessons, practice tasks and quizzes, and it keeps a learning log so it doesn't repeat what you already know.

![An example mentor answer about the @Transactional self-invocation trap in the demo shop](docs/images/mentor-example.png)

*An example of the kind of answer it gives, written for the demo shop. Real answers depend on your project and your assistant.*

## Install

Requirements: **Python 3.8+** (standard library only) and an AI coding assistant that supports Agent Skills. Each skill is a folder under [`skills/`](skills); copy the folders to wherever your assistant looks for skills.

### Claude Code

```bash
git clone https://github.com/Prakashchandra-007/spring-boot-ai-skills.git

# for all your projects
mkdir -p ~/.claude/skills
cp -r spring-boot-ai-skills/skills/* ~/.claude/skills/

# or only for one project (run inside that project)
mkdir -p .claude/skills
cp -r /path/to/spring-boot-ai-skills/skills/* .claude/skills/
```

### GitHub Copilot (VS Code agent mode, Visual Studio, Copilot CLI)

```bash
# for all your projects
mkdir -p ~/.copilot/skills
cp -r spring-boot-ai-skills/skills/* ~/.copilot/skills/

# or only for one project (run inside that project)
mkdir -p .github/skills
cp -r /path/to/spring-boot-ai-skills/skills/* .github/skills/
```

Then open Copilot Chat in **Agent** mode, and allow it to run the Python commands when it asks. Copilot also reads skills from `.claude/skills`.

### Other tools

Zip a skill folder (for example `skills/spring-boot-code-map`) and upload it wherever your tool accepts skills, such as the Claude app, or copy it into the folder your agent reads skills from. Any agent that follows the [Agent Skills standard](https://agentskills.io) can use the folders as they are.

**On Windows**, use `python` or `py` instead of `python3`, and `%USERPROFILE%\.claude\skills` (or `%USERPROFILE%\.copilot\skills`) instead of `~/.claude/skills`.

## How to use

Open your assistant **inside your Spring Boot project** and ask in plain words.

### Code map

| You say | What happens |
|---|---|
| "Create the code map for this project" | Scans the code, writes descriptions, adds guided flows and builds `.project-map/project-map.html` |
| "Update the code map" | Re-scans only changed files, describes only new or changed functions, rebuilds the page and tells you what changed |
| "Continue the code map descriptions" | On big projects, describes the next batch of functions |
| "Add a flow for refunds to the code map" | Adds a guided walkthrough |
| "Which code does this user story touch? ..." | Uses the map to show the flow, the functions you will likely change, similar code to copy, and the risks |

Then open **`.project-map/project-map.html`** in any browser. It is a single file: double-click it, no server needed.

Add `.project-map/` to your `.gitignore`. Teams that want to share descriptions and flows can ignore everything else in the folder instead:

```gitignore
.project-map/*
!.project-map/descriptions.json
!.project-map/flows.json
```

### Mentor

| You say | What happens |
|---|---|
| "What is `@Transactional` and why is it used here?" | A plain explanation: where your project uses it, what Spring does behind the scenes, and common mistakes |
| "Teach me something" or "What should I learn next?" | A short lesson from the roadmap and a small practice task in your codebase |
| "Let me try, give me an exercise" | A real task with hints (not the answer), then a review of your code |
| "Is this right?" | A review of your change that teaches as it goes, matched to your project's style |
| *(paste a stack trace)* | The line that matters, what it means, the likely cause in your code, and the fix |
| "Quiz me" | Five questions built from your own project |

While you work on a story, the mentor adds two or three short "Learning notes" about the Spring concepts you are touching. Your progress is kept in `~/spring-boot-learning/learning-log.md`, outside the company repository.

### A good daily workflow

1. Pick a user story.
2. Search the map for the feature, then **trace** the related API or job.
3. Check **who calls** anything you plan to change.
4. Implement with your assistant in small steps, and ask the mentor about anything you don't understand.
5. Run **"Update the code map"** so the map reflects your changes.

## Privacy: what stays on your machine

- The scripts (`scan.py`, `describe.py`, `build.py`) use only the Python standard library, **make no network calls**, and write only to `<your project>/.project-map/`.
- The generated page is self-contained: **no CDN, no tracking, works offline**.
- **Descriptions are written by your AI assistant**, which reads your code to write them, the same way it reads code when you ask it anything else. Check that your company allows that assistant on your codebase. If it doesn't, you can still [run the scripts without AI](#run-the-scripts-without-ai).
- The skills **never modify your source code**.

## Run the scripts without AI

The map also works without an assistant. Functions then show automatic summaries built from their names, Javadoc and Spring Data query names.

```bash
S=/path/to/spring-boot-ai-skills/skills/spring-boot-code-map/scripts
python3 $S/scan.py  /path/to/your-project     # add --exclude generated,legacy to skip folders
python3 $S/build.py /path/to/your-project --title "My App"
# then open /path/to/your-project/.project-map/project-map.html
```

If you can run the app locally with Actuator, you can pass in the real bean wiring. The map then knows exactly which implementation is injected where, which helps with profiles and `@ConditionalOn...`:

```bash
curl localhost:8080/actuator/beans > beans.json   # needs management.endpoints.web.exposure.include=beans
python3 $S/scan.py /path/to/your-project --beans beans.json
```

Other options of `scan.py`: `--group-by auto|package|name`, `--base-package com.acme`, `--include-tests`, `--snippet-lines 80` and `--no-snippets`. Run any script with `--help` for details.

Helpers:

```bash
python3 $S/describe.py status    <project>    # how many descriptions are missing or out of date
python3 $S/describe.py endpoints <project>    # all APIs, jobs and listeners
python3 $S/describe.py trace     <project> "OrderController#placeOrder" --depth 5
```

To try it on the demo, from the repository root:

```bash
python3 $S/scan.py examples/demo-shop && python3 $S/build.py examples/demo-shop --title "Demo Shop"
```

## What it understands, and its limits

**Understands:**

- Controllers and endpoints (`@GetMapping`, `@RequestMapping(method = ...)`, class-level paths, paths given as constants)
- Services and interfaces. A single implementation is followed automatically. With several, `@Qualifier`, `@Resource` / `@Named`, the bean name matching the field name, `@Primary` and (optionally) Actuator `/beans` pick the right one; otherwise all of them are shown as "one of N implementations"
- `@Bean` factory methods, shown as how a class is created
- Kafka, JMS and RabbitMQ sends linked to their listeners, with topic names from literals, constants, `@Value` fields and `${...}` placeholders in `application*.yml` / `.properties`
- `publishEvent(...)` linked to `@EventListener`, `@TransactionalEventListener` and `ApplicationListener`
- `@Aspect` advice matched to the functions it wraps (`execution`, `within`, `@annotation`, `@within`, `bean`, named pointcuts, `&&` and `||`)
- Same-class calls that bypass Spring's proxy (`@Transactional`, `@Async`, `@Cacheable`, aspects) flagged as warnings
- JPA, MongoDB and MyBatis repositories, with Spring Data query names explained in plain English
- `@Scheduled` jobs and message and event listeners
- Feign clients, linked to the matching API in another service of the same repository
- Calls through `KafkaTemplate`, `RestTemplate`, `WebClient`, `JdbcTemplate`, `JavaMailSender`, Redis, MongoDB and the AWS SDK
- Entities, DTOs, Lombok classes, filters and `@ControllerAdvice`
- Multi-module Maven and Gradle builds, and several microservices in one repository
- Apps organised by feature or by layer (`controller/`, `service/`, ...)

**Tested on:** the included demo (Kafka with `${...}` topics, Spring events, `@Qualifier` / `@Primary`, `@Bean`, an audit aspect and a self-invocation trap) and a fixture project in [`tests/fixtures`](skills/spring-boot-code-map/tests/fixtures) built from parser edge cases. Both are checked by golden-output tests in CI, and a browser test opens every view of their maps. The scanner has also been run by hand on [spring-petclinic](https://github.com/spring-projects/spring-petclinic), [sqshq/piggymetrics](https://github.com/sqshq/piggymetrics) (9 microservices, Feign calls traced across services), [elunez/eladmin](https://github.com/elunez/eladmin), [jhipster-sample-app](https://github.com/jhipster/jhipster-sample-app), [macrozheng/mall](https://github.com/macrozheng/mall) and [mall-swarm](https://github.com/macrozheng/mall-swarm). On mall (750 classes, 14k functions, 7 build modules) the first scan takes about 2 seconds and a re-scan with no changes under 1 second.

**Limits:**

- Java only, not Kotlin or Groovy.
- A call on the result of another call (`orders.load(id).total()`) is followed only while each call returns a project class: chains through `Optional`, collections, streams, other library types or inherited Spring Data methods (`repo.findById(id).orElseThrow()`) stop there.
- It is a fast text-based parser, not a compiler. It does not link reflection and `getBean(...)`, strategy maps or factories chosen at runtime, lambdas stored in variables, topic names built at runtime, pointcuts that use only `args` / `this` / `target`, or profile and `@ConditionalOn...` choices (unless you pass Actuator beans with `--beans`). When it can't decide between implementations, it shows all of them and says so instead of guessing.
- Each class appears once per full name. If two files declare the same class (for example copies of one service kept side by side), the scan warns and shows only one of them; use `--exclude` to choose.
- Code shown in the page is capped at 80 lines per function (change it with `--snippet-lines`, or leave code out with `--no-snippets`).

## FAQ

**Does it work with old Spring Boot 1.x and 2.x projects?**
Yes. It reads source code, not the running app, and it shows whether the project uses `javax.*` or `jakarta.*` so you know which generation you are in. The mentor also recognises plain Spring MVC apps (XML configuration, `web.xml`, no Spring Boot) and teaches through them.

**How long does the first run take on a big project?**
Scanning takes seconds. Writing descriptions takes longer because the assistant reads the code. It describes entry points first and builds the page after the first few batches, so the map is useful early. If more than about 600 items need a description, it asks whether to describe everything now or only entry points and services. Later updates only touch what changed.

**Can my whole team use one map?**
Yes. Commit `descriptions.json` and `flows.json`, and anyone can run `scan.py` and `build.py` to get the same page.

**Does it change my code?**
No. Both skills only read your project. Your assistant changes code only when you ask it to.

## Repository layout

```
skills/
  spring-boot-code-map/
    SKILL.md              instructions the assistant follows
    scripts/              scan.py, describe.py and build.py (command lines) and the code_map/ package
    assets/viewer.html    the page template
    tests/                unit, golden-output and browser tests, and fixture projects
  spring-boot-mentor/
    SKILL.md              instructions the assistant follows
examples/
  demo-shop/              a small fictional Spring Boot shop to try it on
  demo-shop-code-map.html the map built for it (open in a browser)
docs/screenshots/         screenshots of the code map used in this README
docs/images/              banner, demo GIF and mentor example (sources in docs/images/source/)
.github/workflows/        CI: tests, linters and the browser test
```

The [code map README](skills/spring-boot-code-map/README.md) explains how the scanner and the page work.

## Contributing

Issues and pull requests are welcome, especially parser edge cases from real codebases. [CONTRIBUTING.md](CONTRIBUTING.md) explains how to run the tests and what a good bug report contains. Changes are listed in [CHANGELOG.md](CHANGELOG.md).

## Support the project

If these skills save you time, you can support the work through [GitHub Sponsors](https://github.com/sponsors/Prakashchandra-007). A star on the repository helps others find it too.

## License and how to credit

Licensed under the [Apache License 2.0](LICENSE). Copyright 2026 Prakash Chandra Muduli ([@Prakashchandra-007](https://github.com/Prakashchandra-007)).

You are free to use, change and share these skills, including at work and in commercial projects. In return, please give credit:

- If you share a copy or a changed version, keep the [LICENSE](LICENSE) and [NOTICE](NOTICE) files with it. The license requires this.
- If you build on it, write about it or show it, link back to this repository. A line like this is enough:

  > Based on [Spring Boot AI Skills](https://github.com/Prakashchandra-007/spring-boot-ai-skills) by Prakash Chandra Muduli.

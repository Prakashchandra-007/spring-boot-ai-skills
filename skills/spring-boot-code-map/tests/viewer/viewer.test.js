// Browser test of assets/viewer.html. Opens the built maps of the demo shop, the edge-case fixture (scanned
// twice, so it has changes) and a small two-module project, then:
//   * visits every view and checks that nothing throws and that every arrow joins two visible cards;
//   * drives the main interactions as a reader would: search and the API filter, clicking from the
//     system down to a function and back with breadcrumbs, callers and callees, the APIs page, guided
//     flows and the What changed page.
//
// Run from skills/spring-boot-code-map (needs Node 18+ and Playwright with Chromium):
//   node --test tests/viewer/viewer.test.js
"use strict";

const {test, before, after} = require("node:test");
const assert = require("node:assert/strict");
const {execFileSync} = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const {chromium} = require("playwright");

const PAGES_DIR = fs.mkdtempSync(path.join(os.tmpdir(), "code-map-viewer-"));
let browser;

before(async () => {
  const python = process.env.PYTHON || (process.platform === "win32" ? "python" : "python3");
  execFileSync(python, [path.join(__dirname, "build_pages.py"), PAGES_DIR], {stdio: "inherit"});
  browser = await chromium.launch();
});

after(async () => {
  if (browser) await browser.close();
  fs.rmSync(PAGES_DIR, {recursive: true, force: true});
});

// Opens a built page and collects every error it reports.
async function openMap(name) {
  const page = await browser.newPage({viewport: {width: 1400, height: 900}});
  const errors = [];
  page.on("pageerror", error => errors.push(String(error)));
  page.on("console", message => { if (message.type() === "error") errors.push(message.text()); });
  await page.goto("file://" + path.join(PAGES_DIR, name + ".html"));
  return {page, errors};
}

// Views finish (arrows, trace tree) in an animation frame after rendering.
const settle = page => page.evaluate(() => new Promise(resolve => {
  setTimeout(() => requestAnimationFrame(() => requestAnimationFrame(resolve)), 0);
}));

async function go(page, hash) {
  await page.evaluate(target => { location.hash = target; }, hash);
  await settle(page);
}

const text = (page, selector) => page.locator(selector).innerText();
const count = (page, selector) => page.locator(selector).count();

for (const name of ["demo-shop", "edge-project"]) {
  test(`${name}: every view renders without errors`, async () => {
    const {page, errors} = await openMap(name);
    const routes = await page.evaluate(() => {
      const data = window.__DATA__, enc = encodeURIComponent;
      return [
        "#/", "#/endpoints", "#/flows", "#/changes", "#/m/unknown", "#/c/unknown", "#/t/unknown",
        ...data.modules.map(module => "#/m/" + enc(module.id)),
        ...Object.keys(data.classes).map(id => "#/c/" + enc(id)),
        ...Object.values(data.methods).map(method => "#/c/" + enc(method.cls) + "/" + enc(method.id)),
        ...Object.keys(data.methods).map(id => "#/t/" + enc(id))
      ];
    });
    for (const route of routes) {
      await go(page, route);
      assert.ok((await page.locator("#crumbs").innerHTML()).length > 0, "no breadcrumbs on " + route);
      assert.ok((await page.locator("#panel").innerHTML()).length > 0, "empty side panel on " + route);
    }
    assert.deepEqual(errors, []);
    await page.close();
  });
}

test("demo-shop: home, module and class views show the expected boxes", async () => {
  const {page, errors} = await openMap("demo-shop");
  const data = await page.evaluate(() => window.__DATA__);

  await go(page, "#/");
  assert.equal(await count(page, ".card[data-mod]"), data.modules.length);
  assert.ok(await count(page, "svg#edges path.e") > 0, "no arrows between modules");
  assert.match(await page.title(), /Code Map$/);

  await go(page, "#/m/order");
  const firstClass = page.locator(".card[data-cid]:not([data-ghost])").first();
  const classId = await firstClass.getAttribute("data-cid");
  await firstClass.click();
  assert.equal(await text(page, "#panel h2"), data.classes[classId].name, "first click shows the class in the panel");
  await firstClass.click();
  assert.ok((await page.evaluate(() => location.hash)).startsWith("#/c/"), "second click opens the class");

  const placeOrder = Object.values(data.methods).find(method => method.name === "placeOrder" && method.endpoint);
  await go(page, "#/c/" + encodeURIComponent(placeOrder.cls) + "/" + encodeURIComponent(placeOrder.id));
  assert.equal(await text(page, "#panel h2"), "placeOrder()");
  assert.ok(await count(page, ".card.sel") >= 1, "the selected function is highlighted");
  assert.match(await text(page, "#panel"), /who calls it/i);
  assert.deepEqual(errors, []);
  await page.close();
});

test("demo-shop: trace expands, endpoint filter and search find things", async () => {
  const {page, errors} = await openMap("demo-shop");
  const placeOrder = await page.evaluate(() =>
    Object.values(window.__DATA__.methods).find(method => method.name === "placeOrder" && method.endpoint).id);

  await go(page, "#/t/" + encodeURIComponent(placeOrder));
  const threeLevels = await count(page, "#tree li");
  await page.click('[data-tx="8"]');
  await settle(page);
  assert.ok(await count(page, "#tree li") > threeLevels, "expanding everything shows deeper steps");

  await go(page, "#/endpoints");
  const allRows = await count(page, "table.t tr");
  await page.fill("#epf", "zzz-no-match");
  assert.match(await text(page, "#canvas"), /No APIs match/);
  // Typed straight away, before the re-rendered page's next frame: the filter must still react.
  await page.fill("#epf", "");
  await settle(page);  // focus moves to the re-rendered input in a timeout
  assert.equal(await count(page, "table.t tr"), allRows);
  assert.equal(await page.evaluate(() => document.activeElement.id), "epf", "the filter keeps focus while typing");

  await page.fill("#q", "place order");
  assert.ok(await count(page, "#results div[data-href]") > 0, "search finds placeOrder");
  await page.press("#q", "ArrowDown");
  await page.press("#q", "Enter");
  assert.ok((await page.evaluate(() => location.hash)).length > 2, "Enter opens the first result");
  assert.deepEqual(errors, []);
  await page.close();
});

test("demo-shop: a guided flow walks through its steps", async () => {
  const {page, errors} = await openMap("demo-shop");
  const flow = await page.evaluate(() => window.__DATA__.flows[0]);
  assert.ok(flow, "the demo shop has flows");
  await go(page, "#/flows");
  await page.click(`[data-flow="${flow.id}"]`);
  assert.match(await text(page, "#flowStep"), new RegExp(`step 1 of ${flow.steps.length}`));
  await page.click("#fNext");
  assert.match(await text(page, "#flowStep"), /step 2 of/);
  await page.click("#fPrev");
  assert.match(await text(page, "#flowStep"), /step 1 of/);
  await page.click("#fClose");
  assert.equal(await page.isVisible("#flowBar"), false);

  await page.click("#glossBtn");
  assert.equal(await page.isVisible("#gloss"), true);
  await page.click("#glossClose");
  assert.equal(await page.isVisible("#gloss"), false);
  assert.deepEqual(errors, []);
  await page.close();
});

test("edge-project: the changes page lists what the second scan found", async () => {
  const {page, errors} = await openMap("edge-project");
  await go(page, "#/changes");
  const changes = await text(page, "#canvas");
  assert.match(changes, /new classes \(1\)/i);
  assert.match(changes, /RefundService/);
  assert.match(changes, /class Outer/);
  await go(page, "#/");
  assert.ok(await count(page, ".card.chg") > 0, "changed modules are labelled on the map");
  assert.deepEqual(errors, []);
  await page.close();
});

test("schedules are described in words, counting cron's seconds field", async () => {
  const {page, errors} = await openMap("demo-shop");
  const described = await page.evaluate(details => details.map(detail => scheduleText({kind: "scheduled", detail})), [
    "cron = 0 0 2 * * *",
    "cron = 30 15 9 * * MON-FRI",
    "cron = 0 0 2 ? * *",
    "cron = 0 15 * * * *",
    "cron = 0 */5 * * * *",
    "cron = */10 * * * * *",
    "cron = */10 0 2 * * *",
    "cron = 0 15 * * * MON",
    "cron = 30 15 * * * *",
    "fixedRate = 60000",
    "fixedDelay = 5000",
    "fixedRateString = 120000",
    "fixedRate = 5000, timeUnit = TimeUnit.SECONDS"
  ]);
  assert.deepEqual(described, [
    "every day at 02:00",
    "on MON-FRI at 09:15:30",
    "every day at 02:00",
    "every hour at minute 15",
    "every 5 minutes",
    "every 10 seconds",
    "cron */10 0 2 * * *",
    "cron 0 15 * * * MON",
    "cron 30 15 * * * *",
    "every 1 minute(s)",
    "every 5 second(s) after the previous run finishes",
    "every 2 minute(s)",
    "fixedRate = 5000, timeUnit = TimeUnit.SECONDS"
  ]);
  assert.deepEqual(errors, []);
  await page.close();
});

test("automatic summaries read function names, including odd ones", async () => {
  const {page, errors} = await openMap("demo-shop");
  const summaries = await page.evaluate(() => {
    const cls = Object.keys(CLASSES).find(id => CLASSES[id].name === "OrderServiceImpl");
    return ["placeOrder", "_init", "__", "getHTTPStatus", "sync_stock_levels", "<init>"]
      .map(name => methodNameSummary({name, cls}));
  });
  assert.deepEqual(summaries, [
    "Place order.",
    "Sets up.",
    "No description yet for OrderServiceImpl.__().",
    "Gets http status.",
    "Synchronises stock levels.",
    "Creates a OrderServiceImpl and receives the parts it needs."
  ]);
  assert.deepEqual(errors, []);
  await page.close();
});

test("demo-shop: a short getter that is an API stays visible and searchable", async () => {
  const {page, errors} = await openMap("demo-shop");
  const getOrder = await page.evaluate(() =>
    Object.values(window.__DATA__.methods).find(method => method.name === "getOrder" && method.endpoint).id);
  await go(page, "#/c/" + encodeURIComponent(getOrder.split("#")[0]));
  const mainCards = page.locator('#canvas .col.wide > .card[data-mid]');
  assert.ok((await mainCards.evaluateAll(cards => cards.map(card => card.dataset.mid))).includes(getOrder),
    "getOrder() is listed with the main functions, not folded away");

  await page.fill("#q", "getorder");
  const hits = await page.locator("#results div[data-href]").evaluateAll(items => items.map(item => item.textContent));
  assert.ok(hits.some(hit => hit.includes("GET") && hit.includes("OrderController.getOrder()")), "search finds the API getter");
  assert.deepEqual(errors, []);
  await page.close();
});

test("demo-shop: opening a folded getter or constructor shows it", async () => {
  const {page, errors} = await openMap("demo-shop");
  // A folded function can be reached from the "simple getters" fold itself, from flows and from links.
  const folded = await page.evaluate(() => Object.values(METHODS)
    .filter(method => isTrivial(method) && !method.builtin)
    .map(method => method.id).slice(0, 12));
  assert.ok(folded.length > 0, "the demo shop has folded functions");
  for (const methodId of folded) {
    await go(page, "#/c/" + encodeURIComponent(methodId.split("#")[0]) + "/" + encodeURIComponent(methodId));
    const selected = page.locator(".card.sel[data-mid]");
    assert.equal(await selected.count(), 1, "one selected card for " + methodId);
    assert.ok(await selected.isVisible(), methodId + " is visible, not inside a closed fold");
  }
  assert.deepEqual(errors, []);
  await page.close();
});

// Every arrow must join two cards that are drawn exactly once and can be seen.
async function brokenArrows(page) {
  return page.evaluate(() => [...document.querySelectorAll("#canvas path.e")].flatMap(path => [path.dataset.a, path.dataset.b]
    .filter(key => {
      const cards = document.querySelectorAll(`#canvas [data-node="${key}"]`);
      return cards.length !== 1 || !cards[0].getClientRects().length;
    })
    .map(key => location.hash + " -> " + key)));
}

for (const name of ["demo-shop", "edge-project", "two-way"]) {
  test(`${name}: every arrow joins two visible cards`, async () => {
    const {page, errors} = await openMap(name);
    const routes = await page.evaluate(() => [
      "#/",
      ...DATA.modules.map(module => moduleHref(module.id)),
      ...Object.values(METHODS).filter(method => !method.builtin).map(method => methodHref(method.id))
    ]);
    const broken = [];
    for (const route of routes) {
      await go(page, route);
      broken.push(...await brokenArrows(page));
    }
    assert.deepEqual(broken, []);
    assert.deepEqual(errors, []);
    await page.close();
  });
}

test("two-way: a module that calls back is drawn on both sides with its own arrows", async () => {
  const {page, errors} = await openMap("two-way");
  await go(page, "#/m/orders");
  const callers = page.locator(".col").filter({hasText: "Called from other modules"}).locator(".card[data-ghost]");
  const called = page.locator(".col").filter({hasText: "Uses from other modules"}).locator(".card[data-ghost]");
  assert.deepEqual(await callers.evaluateAll(cards => cards.map(card => card.dataset.cid)), ["com.two.billing.BillingService"]);
  assert.deepEqual(await called.evaluateAll(cards => cards.map(card => card.dataset.cid)), ["com.two.billing.BillingService"]);
  // BillingService -> OrderService arrives from the left; OrderService -> BillingService leaves to the right.
  const arrows = await page.evaluate(() => [...document.querySelectorAll("#canvas path.e")].map(path => {
    const card = key => document.querySelector(`[data-node="${key}"]`);
    const side = key => card(key).closest(".col").querySelector("h3").textContent;
    return side(path.dataset.a) + " -> " + side(path.dataset.b);
  }).sort());
  assert.deepEqual(arrows, [
    "Business logic -> Uses from other modules",
    "Called from other modules -> Business logic",
    "Entry points -> Business logic"
  ]);
  assert.deepEqual(errors, []);
  await page.close();
});

test("two-way: removing a class with no functions still shows up as a change", async () => {
  const {page, errors} = await openMap("two-way");
  // The page is built from the scan as is; pretend the second scan only removed an empty class.
  const link = await page.evaluate(() => {
    CHANGES.first = false;
    CHANGES.removedClasses = [{id: "com.two.orders.Marker", name: "Marker"}];
    byId("panel").innerHTML = homePanel();
    const changes = [...document.querySelectorAll("#panel a")].find(a => a.dataset.href === "#/changes");
    return changes ? changes.textContent : null;
  });
  assert.equal(link, "1 change since the previous scan →");
  assert.deepEqual(errors, []);
  await page.close();
});

/* ---------- main interactions, driven the way a reader clicks and types ---------- */

const hash = page => page.evaluate(() => decodeURIComponent(location.hash));
const column = (page, title) => page.locator(".col").filter({has: page.locator("h3", {hasText: title})});
const cardIds = (locator, attribute) => locator.evaluateAll((cards, name) => cards.map(card => card.dataset[name]), attribute);

test("demo-shop: search ranks names first, works from the keyboard and opens the result", async () => {
  const {page, errors} = await openMap("demo-shop");
  await go(page, "#/");

  await page.keyboard.press("/");
  assert.equal(await page.evaluate(() => document.activeElement.id), "q", "/ moves focus to the search box");
  await page.keyboard.type("order service");
  const results = page.locator("#results div[data-href]");
  assert.ok(await page.isVisible("#results"));
  const labels = await results.evaluateAll(items => items.map(item => item.querySelector("b").textContent));
  assert.equal(labels[0], "OrderService", "a class whose name starts with the first word comes first");
  assert.ok(labels.every((label, i) => i === 0 || label !== labels[0]), "each result is listed once");

  // Every result contains every word typed, in its name, id or description.
  const allMatch = await page.evaluate(() => [...document.querySelectorAll("#results div[data-href]")]
    .every(item => ["order", "service"].every(word => SEARCH_INDEX.find(entry => entry.href === item.dataset.href).key.includes(word))));
  assert.ok(allMatch, "every result matches every word");

  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("ArrowDown");
  assert.equal(await page.locator("#results div.act").count(), 1);
  const second = await results.nth(1).getAttribute("data-href");
  assert.match(await results.nth(1).getAttribute("class"), /act/, "arrow keys move the highlight");
  await page.keyboard.press("Enter");
  await settle(page);
  assert.equal(await page.evaluate(() => location.hash), second, "Enter opens the highlighted result");
  assert.equal(await page.isVisible("#results"), false, "the result list closes after opening one");

  await page.fill("#q", "zzz nothing like this");
  assert.equal(await text(page, "#results"), "No matches");
  await page.keyboard.press("Escape");
  assert.equal(await page.isVisible("#results"), false, "Escape closes the result list");

  await page.fill("#q", "POST /api/orders");
  const apiHit = page.locator("#results div[data-href]").first();
  assert.match(await apiHit.innerText(), /POST \/api\/orders/, "API paths are searchable");
  await apiHit.click();
  await settle(page);
  assert.match(await hash(page), /OrderController#placeOrder/, "clicking a result opens it");
  assert.deepEqual(errors, []);
  await page.close();
});

test("demo-shop: the API filter narrows by path, verb, class and description", async () => {
  const {page, errors} = await openMap("demo-shop");
  await go(page, "#/endpoints");
  const pathsShown = () => page.locator("table.t b.path").evaluateAll(cells => cells.map(cell => cell.textContent));
  const all = await page.evaluate(() => Object.values(METHODS).filter(method => method.endpoint).length);
  assert.equal((await pathsShown()).length, all, "every endpoint is listed");

  await page.fill("#epf", "DELETE");
  const deletes = await page.evaluate(() => Object.values(METHODS)
    .filter(method => method.endpoint && method.endpoint.verb === "DELETE").map(method => method.endpoint.path).sort());
  assert.deepEqual((await pathsShown()).sort(), deletes);

  await page.fill("#epf", "inventorycontroller");
  const inventory = await page.evaluate(() => Object.values(METHODS)
    .filter(method => method.endpoint && CLASSES[method.cls].name === "InventoryController").length);
  assert.equal((await pathsShown()).length, inventory, "class names match, ignoring case");
  assert.ok(inventory > 0);

  await page.fill("#epf", "/api/orders");
  assert.ok((await pathsShown()).every(path => path.startsWith("/api/orders")));
  assert.equal(await page.inputValue("#epf"), "/api/orders", "the typed text stays in the box");
  assert.deepEqual(errors, []);
  await page.close();
});

test("demo-shop: clicking down from the system to a function and back with breadcrumbs", async () => {
  const {page, errors} = await openMap("demo-shop");
  await go(page, "#/");
  assert.match(await page.getAttribute('#nav a[data-nav="home"]', "class"), /on/, "Map is the current tab");

  await page.click('.card[data-mod="order"]');
  await settle(page);
  assert.equal(await hash(page), "#/m/order");
  assert.equal(await text(page, "#panel h2"), "Order");
  assert.match(await text(page, "#crumbs"), /Whole system\s*›\s*Order/);

  const service = page.locator('.card[data-cid="com.acme.shop.order.OrderServiceImpl"]').first();
  await service.click();
  assert.equal(await hash(page), "#/m/order", "a first click only selects the class");
  assert.equal(await text(page, "#panel h2"), "OrderServiceImpl");
  assert.match(await service.getAttribute("class"), /\bsel\b/);
  assert.ok(await page.locator("#canvas .card.dim").count() > 0, "classes it does not touch are dimmed");
  await service.click();
  await settle(page);
  assert.equal(await hash(page), "#/c/com.acme.shop.order.OrderServiceImpl", "a second click opens the class");
  const opened = await text(page, "#panel h2");
  assert.match(opened, /\(\)$/, "the class view opens on one of its functions");

  const cancel = page.locator('#canvas .card[data-mid="com.acme.shop.order.OrderServiceImpl#cancelOrder(Long,String)"]').first();
  await cancel.click();
  await settle(page);
  assert.equal(await text(page, "#panel h2"), "cancelOrder()");
  assert.match(await text(page, "#crumbs"), /Whole system\s*›\s*Order\s*›\s*OrderServiceImpl\s*›\s*cancelOrder\(\)/);

  await page.click('#crumbs a:has-text("OrderServiceImpl")');
  await settle(page);
  assert.equal(await hash(page), "#/c/com.acme.shop.order.OrderServiceImpl");
  await page.click('#crumbs a:has-text("Order")');
  await settle(page);
  assert.equal(await hash(page), "#/m/order");
  assert.equal(await text(page, "#panel h2"), "OrderServiceImpl", "the module view remembers the selected class");
  await page.click('#crumbs a:has-text("Whole system")');
  await settle(page);
  assert.equal(await hash(page), "#/");

  // Ghost classes from other modules open straight away.
  await go(page, "#/m/order");
  const ghost = page.locator(".card[data-ghost]").first();
  const ghostId = await ghost.getAttribute("data-cid");
  await ghost.click();
  await settle(page);
  assert.equal(await hash(page), "#/c/" + ghostId);

  for (const [nav, route] of [["endpoints", "#/endpoints"], ["flows", "#/flows"], ["changes", "#/changes"], ["home", "#/"]]) {
    await page.click(`#nav a[data-nav="${nav}"]`);
    await settle(page);
    assert.equal(await hash(page), route);
    assert.match(await page.getAttribute(`#nav a[data-nav="${nav}"]`, "class"), /on/);
  }
  assert.deepEqual(errors, []);
  await page.close();
});

test("demo-shop: the function view shows its callers and callees from the data", async () => {
  const {page, errors} = await openMap("demo-shop");
  const placeOrder = "com.acme.shop.order.OrderServiceImpl#placeOrder(PlaceOrderRequest)";
  await go(page, "#/c/" + encodeURIComponent("com.acme.shop.order.OrderServiceImpl") + "/" + encodeURIComponent(placeOrder));
  const expected = await page.evaluate(id => ({
    callers: [...new Set((callersOf[id] || []).map(caller => caller.from))],
    callees: visibleCallees(METHODS[id]),
    outside: METHODS[id].ext.length
  }), placeOrder);

  assert.deepEqual(await cardIds(column(page, "Who calls it").locator(".card[data-mid]"), "mid"), expected.callers);
  assert.deepEqual(await cardIds(column(page, "placeOrder() calls").locator(".card[data-mid]"), "mid"), expected.callees,
    "callees are listed in code order");
  assert.equal(await column(page, "placeOrder() calls").locator(".card:not([data-mid])").count(), expected.outside,
    "one card per outside call");
  assert.match(await text(page, "#panel"), new RegExp(`Who calls it \\(${expected.callers.length}\\)`, "i"));
  assert.ok(await page.locator("#canvas .card.sel").count() === 1, "the function is highlighted in its class");

  // The event sent to the loyalty listener is labelled with its channel.
  const viaEvent = column(page, "placeOrder() calls").locator('.card[data-mid*="LoyaltyService#onOrderPlaced"]');
  assert.match(await viaEvent.innerText(), /via Spring event: OrderPlacedEvent/);

  // Clicking a callee follows it; its caller list now includes placeOrder.
  const callee = expected.callees[0];
  await column(page, "placeOrder() calls").locator(`.card[data-mid="${callee}"]`).click();
  await settle(page);
  assert.equal(await page.evaluate(() => decodeURIComponent(location.hash.split("/").pop())), callee);
  assert.ok((await cardIds(column(page, "Who calls it").locator(".card[data-mid]"), "mid")).includes(placeOrder));

  // ...and clicking that caller goes back.
  await column(page, "Who calls it").locator(`.card[data-mid="${placeOrder}"]`).click();
  await settle(page);
  assert.equal(await text(page, "#panel h2"), "placeOrder()");

  // A same-class call to a @Transactional function carries the proxy warning on both ends.
  const cancelUnpaid = "com.acme.shop.order.OrderServiceImpl#cancelUnpaidOrders()";
  await go(page, "#/c/" + encodeURIComponent("com.acme.shop.order.OrderServiceImpl") + "/" + encodeURIComponent(cancelUnpaid));
  assert.match(await column(page, "cancelUnpaidOrders() calls").innerText(), /@Transactional, aspect skipped/);
  await go(page, "#/c/" + encodeURIComponent("com.acme.shop.order.OrderServiceImpl") + "/" +
    encodeURIComponent("com.acme.shop.order.OrderServiceImpl#cancelOrder(Long,String)"));
  assert.match(await text(page, "#panel .warnbox"), /Proxy bypassed: cancelUnpaidOrders\(\) calls this/);
  assert.deepEqual(errors, []);
  await page.close();
});

test("demo-shop: the APIs page lists every entry point and outside call, with working links", async () => {
  const {page, errors} = await openMap("demo-shop");
  await go(page, "#/endpoints");
  const expected = await page.evaluate(() => ({
    endpoints: Object.values(METHODS).filter(method => method.endpoint).length,
    triggers: Object.values(METHODS).filter(method => method.trigger).length,
    outside: Object.values(METHODS).reduce((total, method) => total + (method.ext || []).length, 0),
    modules: new Set(Object.values(METHODS).filter(method => method.endpoint).map(method => CLASSES[method.cls].module)).size
  }));
  const tables = page.locator("#canvas table.t");
  assert.equal(await tables.count(), expected.modules + 2, "one table per module with APIs, then jobs, then outside calls");
  assert.equal(await page.locator("#canvas table.t span.verb").count(), expected.endpoints);
  assert.equal(await tables.nth(expected.modules).locator("tr").count() - 1, expected.triggers);
  assert.equal(await tables.nth(expected.modules + 1).locator("tr").count() - 1, expected.outside);
  assert.match(await tables.nth(expected.modules).innerText(), /every day at 02:00|every \d+ (minute|second|hour)/,
    "schedules are described in words");

  // The Kafka send is linked to the listener that receives it.
  const kafkaRow = tables.nth(expected.modules + 1).locator("tr", {hasText: "order-events"}).first();
  assert.match(await kafkaRow.innerText(), /OrderEventListener\.onOrderEvent\(\)/);
  await kafkaRow.locator("td").last().locator("a").first().click();
  await settle(page);
  assert.match(await hash(page), /OrderEventListener#onOrderEvent/);

  // "trace" opens the flow of an API.
  await go(page, "#/endpoints");
  const firstApi = page.locator("#canvas table.t").first().locator("tr:has(span.verb)").first();
  const code = await firstApi.locator("td").nth(3).innerText();
  await firstApi.locator("a", {hasText: "trace"}).click();
  await settle(page);
  assert.match(await hash(page), /^#\/t\//);
  assert.equal(await text(page, "#canvas h2"), "Flow of " + code);
  assert.ok(await page.locator("#tree li").count() > 1, "the trace lists the steps");
  assert.deepEqual(errors, []);
  await page.close();
});

test("edge-project: what changed lists every change with links, and changed cards are labelled", async () => {
  const {page, errors} = await openMap("edge-project");
  await go(page, "#/");
  const changes = await page.evaluate(() => CHANGES);
  const total = ["addedClasses", "added", "changed", "removedClasses", "removed"].reduce((sum, key) => sum + changes[key].length, 0);
  await page.click('#panel a[data-href="#/changes"]');
  await settle(page);
  assert.equal(await hash(page), "#/changes");
  assert.equal(total > 0, true);
  const page_ = await text(page, "#canvas");
  assert.match(page_, new RegExp(`New classes \\(${changes.addedClasses.length}\\)`, "i"));
  assert.match(page_, new RegExp(`New functions \\(${changes.added.length}\\)`, "i"));
  assert.match(page_, new RegExp(`Changed functions \\(${changes.changed.length}\\)`, "i"));
  assert.match(page_, new RegExp(`Removed \\(${changes.removedClasses.length + changes.removed.length}\\)`, "i"));
  assert.match(page_, new RegExp(`Compared with the scan of ${changes.since.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}`));

  // A changed function opens on the map, where its card and class carry the "changed" label.
  const changedId = changes.changed[0];
  const link = page.locator(".sect", {hasText: "Changed functions"}).locator("+ ul a").first();
  await link.click();
  await settle(page);
  assert.equal(await page.evaluate(() => decodeURIComponent(location.hash.split("/").pop())), changedId);
  assert.match(await page.locator(`#canvas .card[data-mid="${changedId}"]`).first().getAttribute("class"), /\bchg\b/);
  await go(page, "#/m/" + encodeURIComponent(await page.evaluate(id => CLASSES[METHODS[id].cls].module, changedId)));
  const changedClass = await page.evaluate(id => METHODS[id].cls, changedId);
  assert.match(await page.locator(`#canvas .card[data-cid="${changedClass}"]`).first().getAttribute("class"), /\bchg\b/);

  // A new class is labelled "new".
  await go(page, "#/changes");
  await page.locator(".sect", {hasText: "New classes"}).locator("+ ul a").first().click();
  await settle(page);
  const newClass = changes.addedClasses[0];
  assert.equal(await hash(page), "#/c/" + newClass);
  await go(page, "#/m/" + encodeURIComponent(await page.evaluate(id => CLASSES[id].module, newClass)));
  assert.match(await page.locator(`#canvas .card[data-cid="${newClass}"]`).first().getAttribute("class"), /\bchg new\b/);
  assert.deepEqual(errors, []);
  await page.close();
});

test("demo-shop: the first scan says there is nothing to compare yet", async () => {
  const {page, errors} = await openMap("demo-shop");
  await go(page, "#/changes");
  assert.match(await text(page, "#canvas .sub"), /This is the first scan/);
  assert.equal(await page.locator('#panel a[data-href="#/changes"]').count(), 0, "no change link on the home panel");
  assert.deepEqual(errors, []);
  await page.close();
});

// Records docs/images/demo.gif: a scripted walk through examples/demo-shop-code-map.html
// with a visible cursor and a caption for each step.
//
//   node record-demo.js            (needs Playwright and ffmpeg)
//
// Frames are captured at 15 fps into a temporary folder, then ffmpeg turns them into a GIF.
const {chromium} = require("playwright");
const {execFileSync} = require("child_process");
const fs = require("fs");
const os = require("os");
const path = require("path");

const MAP = path.resolve(__dirname, "../../../examples/demo-shop-code-map.html");
const GIF = path.resolve(__dirname, "../demo.gif");
const FPS = 15;
const frames = fs.mkdtempSync(path.join(os.tmpdir(), "demo-frames-"));

let frameCount = 0;
let cursorX = 640;
let cursorY = 400;
let caption = "";

const OVERLAY_CSS = `
  #fx-cursor{position:fixed;z-index:99999;pointer-events:none;width:26px;height:26px;transform:translate(-3px,-2px);filter:drop-shadow(0 2px 3px #0006)}
  #fx-ring{position:fixed;z-index:99998;pointer-events:none;border-radius:50%;border:3px solid #2563eb;opacity:0;transform:translate(-50%,-50%)}
  #fx-caption{position:fixed;z-index:99999;left:50%;bottom:22px;transform:translateX(-50%);background:#0b1220ee;color:#fff;
    font:600 19px Inter,"Segoe UI",Helvetica,Arial,sans-serif;padding:11px 22px;border-radius:999px;box-shadow:0 6px 24px #0005;white-space:nowrap}
  #fx-caption b{color:#6ee7a8;margin-right:8px}`;
const OVERLAY_HTML =
  '<svg id="fx-cursor" viewBox="0 0 24 24"><path d="M3 2l17 10-7.5 1.5L9 21z" fill="#fff" stroke="#111" stroke-width="1.6" stroke-linejoin="round"/></svg>' +
  '<div id="fx-ring"></div><div id="fx-caption"></div>';

(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage({viewport: {width: 1280, height: 800}, deviceScaleFactor: 1});
  await page.goto("file://" + MAP);
  await page.waitForTimeout(400);

  // The viewer re-renders on navigation, so the overlay is added again whenever it is missing.
  const addOverlay = () => page.evaluate(([css, html]) => {
    if (document.getElementById("fx")) return;
    const style = document.createElement("style");
    style.textContent = css;
    document.head.appendChild(style);
    const overlay = document.createElement("div");
    overlay.id = "fx";
    overlay.innerHTML = html;
    document.body.appendChild(overlay);
  }, [OVERLAY_CSS, OVERLAY_HTML]);

  const drawOverlay = (ring = 0) => page.evaluate(([x, y, ring, text]) => {
    const cursor = document.getElementById("fx-cursor");
    cursor.style.left = x + "px";
    cursor.style.top = y + "px";
    const circle = document.getElementById("fx-ring");
    circle.style.left = x + "px";
    circle.style.top = y + "px";
    circle.style.opacity = String(ring);
    circle.style.width = circle.style.height = (54 - 30 * ring) + "px";
    const label = document.getElementById("fx-caption");
    label.innerHTML = text;
    label.style.display = text ? "" : "none";
  }, [cursorX, cursorY, ring, caption]);

  const snap = () => page.screenshot({
    path: path.join(frames, `f${String(frameCount++).padStart(4, "0")}.jpg`), type: "jpeg", quality: 92,
  });
  const hold = async seconds => {
    for (let i = 0; i < Math.round(seconds * FPS); i++) await snap();
  };
  const setCaption = async text => {
    caption = text;
    await addOverlay();
    await drawOverlay();
  };

  const moveTo = async (selector, dx = 0.35, dy = 0.4, steps = 14) => {
    const target = page.locator(selector).first();
    await target.scrollIntoViewIfNeeded();
    const box = await target.boundingBox();
    const [fromX, fromY] = [cursorX, cursorY];
    const [toX, toY] = [box.x + box.width * dx, box.y + box.height * dy];
    for (let i = 1; i <= steps; i++) {
      const t = i / steps;
      const eased = t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2;
      cursorX = fromX + (toX - fromX) * eased;
      cursorY = fromY + (toY - fromY) * eased;
      await drawOverlay();
      await snap();
    }
  };

  const click = async (selector, dx, dy) => {
    await moveTo(selector, dx, dy);
    for (const ring of [1, 0.7, 0.4]) {
      await drawOverlay(ring);
      await snap();
    }
    await page.evaluate(() => { document.getElementById("fx").style.display = "none"; });
    await page.locator(selector).first().click();
    await page.waitForTimeout(250);
    // Start every new view at its top-left corner.
    await page.evaluate(() => {
      window.scrollTo(0, 0);
      document.querySelectorAll("*").forEach(element => {
        if (element.scrollTop && !element.closest("#canvas .col")) element.scrollTop = 0;
        if (element.scrollLeft) element.scrollLeft = 0;
      });
    });
    await addOverlay();
    await page.evaluate(() => { document.getElementById("fx").style.display = ""; });
    await drawOverlay();
    await snap();
  };

  const service = '#canvas .card[data-cid="com.acme.shop.order.OrderServiceImpl"]';

  await setCaption("<b>1</b> The whole system: every business area at a glance");
  await hold(2.2);
  await click('.card[data-mod="order"]');
  await setCaption("<b>2</b> Inside a module: classes by role");
  await hold(1.6);
  await click(service);
  await setCaption("<b>2</b> Click a class to see what it touches");
  await hold(1.4);
  await click(service);
  await setCaption("<b>3</b> Every function, with a plain-English description");
  await hold(1.2);
  await click('#canvas .card[data-mid^="com.acme.shop.order.OrderServiceImpl#placeOrder"]');
  await setCaption("<b>3</b> Who calls it, and what it calls, in code order");
  await hold(2.4);
  await click("#panel button.primary", 0.5, 0.5);
  await setCaption("<b>4</b> Trace the full flow: database, Kafka, events, outside APIs");
  await hold(3.2);
  await click('[data-nav="endpoints"]', 0.5, 0.5);
  await setCaption("<b>5</b> Every API, scheduled job and listener");
  await hold(2.2);
  await moveTo("#q", 0.3, 0.5);
  await page.click("#q");
  await setCaption("<b>6</b> Search classes, functions, API paths and descriptions");
  for (const letter of "kafka") {
    await page.keyboard.type(letter);
    await page.waitForTimeout(60);
    await snap();
    await snap();
  }
  await hold(2.2);
  await page.keyboard.press("Escape");
  await click('[data-nav="changes"]', 0.5, 0.5);
  await setCaption("<b>7</b> Run it again: see exactly what changed");
  await hold(2.6);
  await click('[data-nav="home"]', 0.5, 0.5);
  await setCaption("100% offline · one HTML file · free and open source");
  await hold(2.2);
  await browser.close();

  execFileSync("ffmpeg", [
    "-loglevel", "error", "-y", "-framerate", String(FPS), "-i", path.join(frames, "f%04d.jpg"),
    "-vf", "fps=12,split[a][b];[a]palettegen=max_colors=128:stats_mode=diff[p];" +
      "[b][p]paletteuse=dither=bayer:bayer_scale=5:diff_mode=rectangle",
    GIF,
  ]);
  fs.rmSync(frames, {recursive: true, force: true});
  console.log(`${frameCount} frames -> ${GIF}`);
})();

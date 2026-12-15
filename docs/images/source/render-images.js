// Renders docs/images/hero.png and docs/images/mentor-example.png from the HTML files in this folder.
//
//   node render-images.js          (needs Playwright)
const {chromium} = require("playwright");
const path = require("path");

(async () => {
  const browser = await chromium.launch();
  for (const [name, output, height, fullPage] of [
    ["hero.html", "hero.png", 640, false],
    ["mentor.html", "mentor-example.png", 600, true],
  ]) {
    const page = await browser.newPage({viewport: {width: 1280, height}, deviceScaleFactor: 1.5});
    await page.goto("file://" + path.join(__dirname, name));
    await page.waitForTimeout(300);
    await page.screenshot({path: path.resolve(__dirname, "..", output), fullPage});
    await page.close();
  }
  await browser.close();
})();

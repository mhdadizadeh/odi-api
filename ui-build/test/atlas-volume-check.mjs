// Atlas browser volume measurement on invented sibling groups.
// Run: python tools/dev/serve_synthetic.py --atlas-volume 300 --port N
//      PATH=/opt/mermaid-cli/node/bin:$PATH node ui-build/test/atlas-volume-check.mjs URL [runs]
import { createRequire } from "node:module";
const require = createRequire("/opt/mermaid-cli/");
const puppeteer = require("puppeteer");
const base = process.argv[2] || "http://127.0.0.1:8771";
const runs = Number(process.argv[3] || 12);
if (!Number.isInteger(runs) || runs < 3 || runs > 30) throw new Error("runs must be 3..30");

const browser = await puppeteer.launch({executablePath: "/usr/bin/google-chrome",
  args: ["--no-sandbox", "--disable-gpu", "--no-proxy-server"]});
const samples = [];
const quantile = (xs, q) => {const a = [...xs].sort((x, y) => x - y); return a[Math.ceil(q * a.length) - 1];};
const settle = page => page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
try {
  for (let run = 0; run < runs; run++) {
    const page = await browser.newPage();
    await page.evaluateOnNewDocument(() => {
      window.__atlasLongTasks = [];
      new PerformanceObserver(list => window.__atlasLongTasks.push(...list.getEntries().map(e => e.duration)))
        .observe({type: "longtask", buffered: true});
    });
    await page.setViewport({width: 1400, height: 1000});
    const errors = [];
    page.on("pageerror", e => errors.push(String(e)));
    page.on("console", m => {if (m.type() === "error" && !m.text().startsWith("Failed to load resource")) errors.push(m.text());});
    await page.goto(base + "/workspace/", {waitUntil: "domcontentloaded"});
    if (await page.$("input[type=password]")) {
      await page.type("input:not([type=password])", "analyst");
      await page.type("input[type=password]", "a-long-enough-password");
      await page.click("button.button-primary");
    }
    await page.waitForSelector("nav button");
    await page.evaluate(() => [...document.querySelectorAll("nav button")].find(b => b.textContent.trim() === "Atlas").click());
    await page.waitForFunction(() => document.querySelectorAll("main .react-flow__node").length === 2, {timeout: 30000});

    const measure = async (selector, count) => {
      const started = await page.evaluate(() => performance.now());
      await page.evaluate(s => document.querySelector(s).click(), selector);
      try {
        await page.waitForFunction(n => document.querySelectorAll("main .react-flow__node").length === n,
          {timeout: 60000}, count);
      } catch (error) {
        const actual = await page.$$eval("main .react-flow__node", n => n.length);
        const status = await page.$eval("main", m => m.innerText.slice(0, 500));
        throw new Error(`expected ${count} nodes after ${selector}, saw ${actual}: ${status}`, {cause: error});
      }
      await settle(page);
      const ended = await page.evaluate(() => performance.now());
      return ended - started;
    };
    const expand100 = await measure('button[aria-label="Expand Synthetic project"]', 103);
    const more200 = await measure("main .atlas-more", 203);
    const more247 = await measure("main .atlas-more", 250);
    const rejectStart = await page.evaluate(() => performance.now());
    await page.evaluate(() => document.querySelector("main .atlas-more").click());
    await page.waitForFunction(() => document.querySelector("main [role=status]")?.textContent.includes("250-item"), {timeout: 10000});
    await settle(page);
    const rejectEnd = await page.evaluate(() => performance.now());
    const metrics = await page.metrics();
    const longTasks = await page.evaluate(() => window.__atlasLongTasks || []);
    const nodes = await page.$$eval("main .react-flow__node", n => n.length);
    if (nodes !== 250 || errors.length) throw new Error(`run ${run + 1}: nodes=${nodes}; errors=${errors.join(" | ")}`);
    samples.push({expand_103_ms: expand100, more_203_ms: more200, more_250_ms: more247,
      reject_at_cap_ms: rejectEnd - rejectStart, heap_mb: metrics.JSHeapUsedSize / 1048576,
      long_tasks: longTasks.length, long_task_total_ms: longTasks.reduce((a, b) => a + b, 0)});
    await page.close();
  }
} finally {
  await browser.close();
}
const fields = ["expand_103_ms", "more_203_ms", "more_250_ms", "reject_at_cap_ms", "heap_mb", "long_task_total_ms"];
const summary = Object.fromEntries(fields.map(k => [k, {p50: quantile(samples.map(x => x[k]), .5),
  p95: quantile(samples.map(x => x[k]), .95), max: Math.max(...samples.map(x => x[k]))}]));
console.log(JSON.stringify({fixture: "invented 300 sibling folders", viewport: "1400x1000", runs, visible_cap: 250,
  summary, samples}, null, 2));

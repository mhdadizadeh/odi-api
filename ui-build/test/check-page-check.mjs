// Guided check and problem report browser check on invented data (run: node ui-build/test/check-page-check.mjs URL [shots])
// Server: python tools/dev/serve_synthetic.py --linked --port N  (with ODIAPI_JOURNAL pointing at a throw-away directory)
import { createRequire } from "node:module";
import { mkdirSync } from "node:fs";
const require = createRequire("/opt/mermaid-cli/");
const puppeteer = require("puppeteer");
const base = process.argv[2] || "http://127.0.0.1:8768";
const shots = process.argv[3] || "";
if (shots) mkdirSync(shots, { recursive: true });
const problems = [];
const ok = (c, w) => { if (!c) problems.push(w); console.log((c ? "PASS " : "FAIL ") + w); };
const browser = await puppeteer.launch({ executablePath: "/usr/bin/google-chrome", args: ["--no-sandbox", "--disable-gpu", "--no-proxy-server"] });
const page = await browser.newPage();
await page.setViewport({ width: 1400, height: 1000 });
const errors = [], external = [], posted = [];
page.on("pageerror", (e) => errors.push(String(e)));
page.on("console", (m) => { if (m.type() === "error" && !m.text().startsWith("Failed to load resource")) errors.push(m.text()); });
page.on("request", (r) => {
  const u = r.url();
  if (!u.startsWith(base) && !u.startsWith("data:") && !u.startsWith("blob:")) external.push(u);
  if (u.includes("/api/ui-feedback") && r.method() === "POST") posted.push(r.postData() || "");
});
await page.goto(base + "/workspace/", { waitUntil: "domcontentloaded" });
await page.type("input:not([type=password])", "analyst");
await page.type("input[type=password]", "a-long-enough-password");
await page.click("button.button-primary");
await page.waitForSelector("nav button");
const nav = (n) => page.evaluate((x) => [...document.querySelectorAll("nav button")].find((b) => b.textContent.trim() === x).click(), n);
const text = () => page.$eval("main", (m) => m.innerText);
const waitText = (t, ms = 120000) => page.waitForFunction((x) => document.querySelector("main").innerText.includes(x), { timeout: ms }, t);

await nav("Check");
await waitText("Run the guided check");
ok((await text()).includes("What leaves this page"), "the page says exactly what leaves it");
await page.evaluate(() => [...document.querySelectorAll("main button")].find((b) => b.textContent.includes("Run the guided check")).click());
await waitText("Guided check running", 20000).catch(() => {});
await waitText("will be in the next return file");
const rows = await page.$$eval('main table[aria-label="Guided check results"] tbody tr', (r) => r.map((x) => x.innerText.replace(/\s+/g, " ")));
ok(rows.length === 15, "all fifteen steps report a result: " + rows.length);
const done = rows.filter((r) => /Done/.test(r)).length;
ok(done >= 9, "most steps ran on the invented repository (" + done + " done): " + rows.join(" | "));
ok(!rows.some((r) => /Failed|Did not finish/.test(r)), "no step failed or timed out");
if (shots) await page.screenshot({ path: shots + "/check-result.png" });
ok(posted.length >= 1 && posted.every((b) => !/Synthetic|LOAD_FACT|OTHER_MAPPING|Pipelines|analyst/.test(b)), "what was sent contains no names: " + posted[0]);
const sent = JSON.parse(posted[0]);
ok(sent.kind === "selfcheck" && sent.steps.length === 15 && Object.keys(sent).sort().join() === "browser,completed,failed_4xx,failed_5xx,failed_network,js_errors,kind,steps,total_ms",
  "the report has exactly the agreed keys");

await page.evaluate(() => [...document.querySelectorAll("header button")].find((b) => b.textContent.includes("Report a problem")).click());
await page.waitForSelector('aside[aria-label="Report a problem"] select');
await page.select('aside[aria-label="Report a problem"] select:nth-of-type(1)', "Atlas").catch(() => {});
const selects = await page.$$('aside[aria-label="Report a problem"] select');
await selects[1].select("too_slow");
await page.evaluate(() => [...document.querySelectorAll('aside[aria-label="Report a problem"] button')].find((b) => b.textContent.includes("Record")).click());
await waitText("Recorded on this host", 20000);
const problem = JSON.parse(posted[posted.length - 1]);
ok(problem.kind === "problem" && problem.category === "too_slow" && Object.keys(problem).length === 3, "a problem report is a page word and a category word only");
ok(errors.length === 0, "no page errors" + (errors.length ? ": " + errors.join(" | ") : ""));
ok(external.length === 0, "no request leaves the origin");
await browser.close();
if (problems.length) { console.log("FAILED " + problems.length); process.exit(1); }
console.log("all guided check checks passed");

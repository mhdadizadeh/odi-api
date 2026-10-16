// Atlas dataflow-overlay browser check on invented data
// run: python tools/dev/serve_synthetic.py --linked --port N ; node ui-build/test/atlas-dataflow-check.mjs URL [screenshot dir]
// Expects LOAD_FACT (in "Daily loads") to write a dataset that OTHER_MAPPING (in "Pipelines") reads, by resolved references.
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
const errors = [], external = [];
page.on("pageerror", (e) => errors.push(String(e)));
page.on("console", (m) => { if (m.type() === "error" && !m.text().startsWith("Failed to load resource")) errors.push(m.text()); });
page.on("request", (r) => { const u = r.url(); if (!u.startsWith(base) && !u.startsWith("data:") && !u.startsWith("blob:")) external.push(u); });
await page.goto(base + "/workspace/", { waitUntil: "domcontentloaded" });
await page.type("input:not([type=password])", "analyst");
await page.type("input[type=password]", "a-long-enough-password");
await page.click("button.button-primary");
await page.waitForSelector("nav button");
const nav = (n) => page.evaluate((x) => [...document.querySelectorAll("nav button")].find((b) => b.textContent.trim() === x).click(), n);
const click = (sel) => page.evaluate((s) => document.querySelector(s).click(), sel);
const text = () => page.$eval("main", (m) => m.innerText);
const waitText = (t) => page.waitForFunction((x) => document.querySelector("main").innerText.includes(x), { timeout: 20000 }, t);
const waitNodes = (n) => page.waitForFunction((x) => document.querySelectorAll("main .react-flow__node").length >= x, { timeout: 20000 }, n);

await nav("Atlas");
await waitNodes(2);
await page.evaluate(() => [...document.querySelectorAll("main .atlas-lens button")].find((b) => b.textContent.trim() === "Dataflow").click());
await waitText("Dataflow") ;
await waitNodes(2);
await waitText("share");
ok((await text()).includes("1 mapping pair share 1 dataset by exact reference") && (await text()).includes("1 name-only"),
  "the overlay reports what the whole snapshot links and what it leaves out");
await click('button[aria-label="Expand Synthetic project"]');
await waitText("Pipelines");
await click('button[aria-label="Expand Pipelines"]');
await waitText("Daily loads");
await page.waitForFunction(() => document.querySelectorAll('main .react-flow__edge').length >= 1 && /1 link/.test(document.querySelector('main').innerText), { timeout: 20000 });
const label = await page.$$eval("main .react-flow__edge", (e) => e.map((x) => x.getAttribute("data-testid") || x.id));
ok(label.some((l) => l.includes("flow:odi:folder:11->odi:mapping:2")), "a link is drawn from the folder that holds the writer to the mapping that reads: " + label.join(","));
if (shots) { await page.evaluate(() => new Promise((r) => setTimeout(r, 900))); await page.screenshot({ path: shots + "/atlas-dataflow.png" }); }

await page.evaluate(() => document.querySelector("main .atlas-table summary").click());
await page.evaluate(() => [...document.querySelectorAll('main [aria-label="Resolved links between visible items"] button')][0].click());
await waitText("Resolved links");
const detail = await page.$eval('main [aria-label="Resolved links"]', (s) => s.innerText.replace(/\s+/g, " "));
ok(/LOAD_FACT writes, OTHER_MAPPING reads/.test(detail) && detail.includes("SYN.SHARED_STAGE"), "an edge lists the mappings and the dataset behind it: " + detail);
ok(!detail.includes("GUESS"), "a name-only reference is never offered as a link");

await click('button[aria-label="Expand Daily loads"]');
await waitText("LOAD_FACT");
await page.waitForSelector('main [data-testid="rf__edge-flow:odi:mapping:1->odi:mapping:2"]', { timeout: 20000 });
const after = await page.$$eval("main .react-flow__edge", (e) => e.map((x) => x.getAttribute("data-testid") || x.id));
ok(after.some((l) => l.includes("flow:odi:mapping:1->odi:mapping:2")), "after opening the folder the link attaches to the mapping itself: " + after.join(","));

await page.evaluate(() => [...document.querySelectorAll("main .atlas-lens button")].find((b) => b.textContent.trim() === "Structure").click());
await waitText("Cyclic folder");
ok((await page.$$('main .react-flow__edge')).length === 0, "the structure lens draws no links");
ok(errors.length === 0, "no page errors" + (errors.length ? ": " + errors.join(" | ") : ""));
ok(external.length === 0, "no request leaves the origin");
await browser.close();
if (problems.length) { console.log("FAILED " + problems.length); process.exit(1); }
console.log("all dataflow atlas checks passed");

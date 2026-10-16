// Atlas workflow-lens browser check on invented data (run: node ui-build/test/atlas-workflow-check.mjs URL [screenshot dir])
// Expects tools/dev/serve_synthetic.py: package PK_LOAD in "Daily loads", load plan "Synthetic load plan" with a group,
// a scenario task and a stray task whose parent is missing.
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
await page.evaluate(() => [...document.querySelectorAll("main .atlas-lens button")].find((b) => b.textContent.trim() === "Workflow").click());
await waitText("Load plans");
const roots = await page.$$eval("main .atlas-card", (c) => c.map((x) => x.innerText.replace(/\s+/g, " ")));
ok(roots.some((r) => r.includes("Synthetic project") && /1 package/.test(r)) && roots.some((r) => r.startsWith("▸ load plans Load plans") || r.includes("Load plans")),
  "the workflow lens starts with projects counted in packages and one Load plans container: " + roots.join(" | "));
ok(!(await text()).includes("LOAD_FACT"), "mappings are not part of the workflow lens");
if (shots) await page.screenshot({ path: shots + "/atlas-workflow-collapsed.png" });

await click('button[aria-label="Expand Synthetic project"]');
await waitText("Pipelines");
await click('button[aria-label="Expand Pipelines"]');
await waitText("Daily loads");
await click('button[aria-label="Expand Daily loads"]');
await waitText("PK_LOAD");
await click('button[aria-label="Expand PK_LOAD"]');
await page.waitForFunction(() => document.querySelectorAll("main .atlas-op").length >= 1, { timeout: 20000 });
const steps = await page.$$eval("main .atlas-op", (c) => c.map((x) => x.innerText.replace(/\s+/g, " ")));
ok(steps.length >= 1 && steps.every((s) => s.includes("step") && s.includes("runs")), "a package opens into steps that say what they run: " + steps.join(" | "));
if (shots) await page.screenshot({ path: shots + "/atlas-workflow-package.png" });

await click('button[aria-label="Expand Load plans"]');
await waitText("Synthetic load plan");
await click('button[aria-label="Expand Synthetic load plan"]');
await waitText("Group");
await click('button[aria-label="Expand Group"]');
await waitText("Scenario task");
const task = await page.evaluate(() => [...document.querySelectorAll("main .atlas-card")].find((c) => c.innerText.includes("Scenario task")).innerText.replace(/\s+/g, " "));
ok(/scenario/i.test(task) && /SYN_SCENARIO/.test(task), "a load plan step names its scenario: " + task);
if (shots) await page.screenshot({ path: shots + "/atlas-workflow-loadplan.png" });
await page.evaluate(() => [...document.querySelectorAll("main .atlas-head")].find((h) => h.innerText.includes("Orphan task fixture")).click());
await page.waitForFunction(() => document.querySelector("main .atlas-selection")?.innerText.includes("missing parent"), { timeout: 10000 });
ok(true, "a load plan step with a missing parent is kept and says so");

await page.type("main input", "pk_");
await page.evaluate(() => [...document.querySelectorAll("main button")].find((b) => b.textContent.trim() === "Search").click());
await page.waitForSelector('main [aria-label="Search results"] button');
ok((await page.$eval('main [aria-label="Search results"]', (s) => s.innerText)).includes("PK_LOAD"), "search in the workflow lens finds packages");

await page.evaluate(() => [...document.querySelectorAll("main .atlas-lens button")].find((b) => b.textContent.trim() === "Structure").click());
await waitText("Cyclic folder");
ok((await page.$$("main .atlas-op")).length === 0 && !(await text()).includes("Load plans"), "switching back to the structure lens starts collapsed again");
ok(errors.length === 0, "no page errors" + (errors.length ? ": " + errors.join(" | ") : ""));
ok(external.length === 0, "no request leaves the origin");
await browser.close();
if (problems.length) { console.log("FAILED " + problems.length); process.exit(1); }
console.log("all workflow atlas checks passed");

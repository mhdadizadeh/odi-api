// Atlas browser check on invented data (run: node ui-build/test/atlas-check.mjs URL [screenshot dir])
// Expects tools/dev/serve_synthetic.py: project "Synthetic project" > folder "Pipelines" > folder "Daily loads" > LOAD_FACT,
// mappings OTHER_MAPPING and EMPTY_ONE in "Pipelines", and a cyclic folder at the top level.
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
const head = (name) => page.evaluate((n) => [...document.querySelectorAll("main .atlas-head")].find((h) => h.innerText.includes(n) && !h.closest(".atlas-op")), name);

await nav("Atlas");
await waitNodes(2);
const roots = await page.$$eval("main .atlas-card", (c) => c.map((x) => x.innerText.replace(/\s+/g, " ")));
ok(roots.length === 2 && roots.some((r) => r.includes("Synthetic project")) && (await page.$$("main .atlas-op")).length === 0,
  "the atlas starts collapsed: the project and a cyclic container, no operations");
const project = roots.find((r) => r.includes("Synthetic project"));
ok(/3 mappings/.test(project) && /Known|Partial|Not determined|No content/.test(project), "a card inventories its descendants: " + project);
if (shots) { await new Promise((r) => setTimeout(r, 900)); await page.screenshot({ path: shots + "/atlas-collapsed.png" }); }

await click('button[aria-label="Expand Synthetic project"]');
await waitText("Pipelines");
await click('button[aria-label="Expand Pipelines"]');
await waitText("Daily loads");
ok((await text()).includes("OTHER_MAPPING") && (await text()).includes("EMPTY_ONE"), "opening a folder shows its folders and mappings");
const empty = await page.evaluate(() => [...document.querySelectorAll("main .atlas-card")].find((c) => c.innerText.includes("EMPTY_ONE")).innerText);
ok(/No content in snapshot/.test(empty) && !/▸/.test(empty), "a mapping without components says so and cannot be opened");

await click('button[aria-label="Expand Daily loads"]');
await waitText("LOAD_FACT");
await click('button[aria-label="Expand LOAD_FACT"]');
await page.waitForFunction(() => document.querySelectorAll("main .atlas-op").length >= 3, { timeout: 20000 });
ok((await page.$$("main .react-flow__edge")).length >= 2, "opening a mapping shows its connected operations");
if (shots) { await new Promise((r) => setTimeout(r, 900)); await page.screenshot({ path: shots + "/atlas-expanded.png" }); }

await page.evaluate(() => [...document.querySelectorAll("main .atlas-head")].find((h) => h.innerText.includes("LOAD_FACT") && !h.closest(".atlas-op")).click());
await page.waitForSelector("main .atlas-selection");
ok((await page.$eval("main .atlas-selection", (s) => s.innerText)).includes("Open in Mapping"), "selecting a mapping offers to open it in Mapping");
await page.evaluate(() => [...document.querySelectorAll("main .atlas-selection button")].find((b) => b.textContent.includes("Open in Mapping")).click());
await waitNodes(2);
ok((await page.$eval("main select[aria-label=Mapping]", (s) => s.options[s.selectedIndex].text)).includes("LOAD_FACT"), "Open in Mapping lands on that mapping");

await nav("Atlas");
await waitNodes(2);
await page.type("main input", "other");
await page.evaluate(() => [...document.querySelectorAll("main button")].find((b) => b.textContent.trim() === "Search").click());
await page.waitForSelector('main [aria-label="Search results"] button');
await click('main [aria-label="Search results"] button');
await page.waitForFunction(() => document.querySelector("main .atlas-selection")?.innerText.includes("OTHER_MAPPING"), { timeout: 20000 });
await waitText("Pipelines");
ok((await text()).includes("Pipelines") && (await page.$eval("main .atlas-selection", (s) => s.innerText)).includes("OTHER_MAPPING"),
  "search reveals the path to the item and selects it");

await page.evaluate(() => [...document.querySelectorAll("main .atlas-head")].find((h) => h.innerText.includes("Cyclic folder")).click());
await page.waitForFunction(() => document.querySelector("main .atlas-selection")?.innerText.includes("cyclic parent chain"), { timeout: 10000 });
ok(true, "a cyclic container is shown at the top level with its reason, not under a guessed parent");

await page.evaluate(() => [...document.querySelectorAll("main .atlas-head")].find((h) => h.innerText.includes("Pipelines")).dispatchEvent(new MouseEvent("dblclick", { bubbles: true })));
await page.waitForFunction(() => [...document.querySelectorAll("main button")].some((b) => b.textContent.includes("Show whole repository")), { timeout: 10000 });
ok(!(await page.$$eval("main .atlas-head", (h) => h.some((x) => x.innerText.includes("Synthetic project") || x.innerText.includes("Cyclic folder")))),
  "double-click focuses a branch (the rest is no longer drawn)");
await page.evaluate(() => [...document.querySelectorAll("main button")].find((b) => b.textContent.includes("Show whole repository")).click());
await page.waitForFunction(() => ![...document.querySelectorAll("main button")].some((b) => b.textContent.includes("Show whole repository")), { timeout: 10000 });
ok(true, "the whole repository can be shown again");

await page.evaluate(() => document.querySelector("main .atlas-table summary").click());
const items = await page.$$eval("main .atlas-table [role=treeitem]", (n) => n.length);
ok(items >= 3, "the table view lists the visible items (" + items + ")");
ok(errors.length === 0, "no page errors" + (errors.length ? ": " + errors.join(" | ") : ""));
ok(external.length === 0, "no request leaves the origin");
await browser.close();
if (problems.length) { console.log("FAILED " + problems.length); process.exit(1); }
console.log("all atlas checks passed");

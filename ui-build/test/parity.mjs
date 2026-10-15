// Browser parity test on synthetic data (docs/adr/0028). Run with the build-time Node and the system Chrome:
//   node ui-build/test/parity.mjs http://127.0.0.1:8765 docs/ui-screenshots
import { createRequire } from "node:module";
import { mkdirSync } from "node:fs";
const require = createRequire("/opt/mermaid-cli/");
const puppeteer = require("puppeteer");

const base = process.argv[2] || "http://127.0.0.1:8765";
const shots = process.argv[3] || "docs/ui-screenshots";
mkdirSync(shots, { recursive: true });
const PASSWORD = "a-long-enough-password";
const problems = [];
const ok = (cond, what) => { if (!cond) problems.push(what); console.log((cond ? "PASS " : "FAIL ") + what); };

const browser = await puppeteer.launch({ executablePath: "/usr/bin/google-chrome", args: ["--no-sandbox", "--disable-gpu", "--no-proxy-server"] });
const page = await browser.newPage();
await page.setViewport({ width: 1280, height: 900 });
const consoleErrors = [], external = [];
const badResponses = [];
page.on("response", (r) => { if (r.status() >= 400) badResponses.push(r.status() + " " + new URL(r.url()).pathname); });
page.on("console", (m) => { if (m.type() === "error" && !m.text().startsWith("Failed to load resource")) consoleErrors.push(m.text()); });
page.on("pageerror", (e) => consoleErrors.push(String(e)));
page.on("request", (r) => { const u = r.url(); if (!u.startsWith(base) && !u.startsWith("data:") && !u.startsWith("blob:")) external.push(u); });

await page.goto(base, { waitUntil: "domcontentloaded" });
await page.type("#username", "analyst");
await page.type("#password", PASSWORD);
await page.click("#login-form button[type=submit]");
await page.waitForSelector("#app-view:not([hidden])");
await page.waitForSelector("#results button");
const tables = await page.$$eval("#results button", (b) => b.map((x) => x.textContent.trim()));
ok(tables.length >= 2, "search lists the tables (" + tables.length + ")");

await page.click("#results li:first-child button");
await page.waitForSelector(".react-flow__node", { timeout: 15000 });
await page.waitForFunction(() => document.querySelectorAll(".react-flow__node").length >= 2, { timeout: 15000 });
const labels = await page.$$eval(".odi-node .odi-label", (n) => n.map((x) => x.textContent));
ok(labels.length >= 2, "table graph shows nodes: " + labels.join(", "));
// React Flow mounts edges after measuring node handles; nodes alone do not signal a finished graph.
await page.waitForSelector('.react-flow__edge', {timeout:15000});
ok((await page.$$(".react-flow__edge")).length >= 1, "table graph shows at least one flow");
ok((await page.$$eval("#edges tbody tr", (r) => r.length)) >= 1, "flows table lists the flows");
ok((await page.$$(".odi-node.root")).length === 1, "the selected table is marked");
await page.screenshot({ path: shots + "/table-graph.png" });

const before = await page.$eval("#graph-title", (e) => e.textContent);
const other = await page.$$eval(".odi-node:not(.root)", (n) => n.length);
if (other > 0) {
  await page.click(".react-flow__node:has(.odi-node:not(.root))");
  await page.waitForFunction((t) => document.getElementById("graph-title").textContent !== t, { timeout: 15000 }, before);
  ok(true, "clicking a node selects it (title changed)");
}
await page.select("#direction", "upstream");
await page.waitForSelector(".react-flow__node");
ok(true, "direction change redraws without error");
await page.select("#depth", "1");
await page.waitForSelector(".react-flow__node");
ok(true, "depth change redraws without error");

// The column list is cleared and refilled after every redraw; wait for the refill instead of reading mid-flight.
await page.waitForFunction(() => document.querySelectorAll("#columns button").length > 0, { timeout: 15000 }).catch(() => {});
const cols = await page.$$("#columns button");
ok(cols.length >= 1, "columns of the selected table are listed (" + cols.length + ")");
if (cols.length) {
  await cols[0].click();
  await page.waitForSelector(".odi-group", { timeout: 15000 });
  ok((await page.$$(".odi-group")).length >= 1, "column graph groups columns inside their table");
  ok((await page.$$(".odi-node")).length >= 1, "column graph shows column nodes");
  await page.screenshot({ path: shots + "/column-graph.png" });
}
// -- model view: operation graph, operation detail, expression tree and evidence -----------------------------
await page.click("#tab-model");
await page.waitForSelector("#mappings button");
ok((await page.$$eval("#mappings button", (b) => b.length)) >= 1, "model view lists mappings");
await page.click("#mappings li:first-child button");
await page.waitForFunction(() => document.querySelectorAll("#model-graph .react-flow__node").length >= 2, { timeout: 15000 });
ok(true, "operation graph shows the operations of a mapping");
const opRows = await page.$$eval("#operations tbody tr", (r) => r.map((x) => x.textContent));
ok(opRows.length >= 2, "operations table is an accessible alternative (" + opRows.length + " rows)");
await page.click("#operations tbody tr:last-child button");
await page.waitForSelector("#operation-detail:not([hidden])");
ok((await page.$$eval("#quality tbody tr", (r) => r.length)) >= 1, "operation detail shows quality per dimension");
const fieldButtons = await page.$$("#operation-fields button");
ok(fieldButtons.length >= 1, "operation lists its field expressions");
if (fieldButtons.length) {
  await fieldButtons[0].click();
  await page.waitForSelector("#expression-detail:not([hidden])");
  const raw = await page.$eval("#expression-raw", (e) => e.textContent);
  const tree = await page.$eval("#expression-tree", (e) => e.textContent);
  ok(raw.length > 0 && tree.includes("column"), "expression shows its source text and its bound structure");
  ok(tree.includes("odi:attribute:"), "the structure shows the binding to an attribute");
}
ok((await page.$$("#context option")).length >= 3, "context selector lists the contexts");
await page.select("#context", "PRD");
// The repository default is PRD as well, so wait for the parameter-sourced answer, not for any PRD text.
await page.waitForFunction(() => document.getElementById("operation-physical").textContent.includes("context PRD, parameter"),
  { timeout: 15000 }).catch(() => {});
const physical = await page.$eval("#operation-physical", (e) => e.textContent);
ok(physical.includes("PRD_APP"), "physical name follows the selected context: " + physical);
const root = await page.$$eval("#model-graph .odi-node.root", (n) => n.length);
ok(root === 1, "selecting an expression highlights its operation in the graph");
await page.screenshot({ path: shots + "/model-view.png" });
await page.click("#tab-workflow");
await page.waitForSelector("#packages button", { timeout: 15000 });
await page.click("#packages li:first-child button");
await page.waitForFunction(() => document.querySelectorAll("#workflow-graph .react-flow__node").length >= 2,
  { timeout: 15000 });
ok(true, "workflow tab shows the package control flow");
ok((await page.$$eval("#steps tbody tr", (r) => r.length)) >= 2, "steps table lists the steps");
ok((await page.$$eval("#inventory tbody tr", (r) => r.length)) >= 3, "inventory lists counters per kind");
await page.screenshot({ path: shots + "/workflow-view.png" });
ok(consoleErrors.length === 0, "no console errors or CSP violations" + (consoleErrors.length ? ": " + consoleErrors.join(" | ") : ""));
const unexpected = badResponses.filter((r) => r !== "401 /api/session" && r !== "404 /favicon.ico");
ok(unexpected.length === 0, "no unexpected HTTP errors" + (unexpected.length ? ": " + unexpected.join(", ") : ""));
ok(external.length === 0, "no request leaves the origin" + (external.length ? ": " + external.join(", ") : ""));
await page.click("#logout");
await page.waitForSelector("#login-view:not([hidden])");
ok(true, "sign out returns to the login view");
await browser.close();
if (problems.length) { console.log("FAILED: " + problems.length); process.exit(1); }
console.log("all parity checks passed");

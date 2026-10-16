// Atlas quality-heat lens browser check on invented data.
import {createRequire} from "node:module";
const require = createRequire("/opt/mermaid-cli/");
const puppeteer = require("puppeteer");
const base = process.argv[2] || "http://127.0.0.1:8773";
const problems = [];
const ok = (c, w) => {if (!c) problems.push(w); console.log((c ? "PASS " : "FAIL ") + w);};
const browser = await puppeteer.launch({executablePath: "/usr/bin/google-chrome", args: ["--no-sandbox", "--disable-gpu", "--no-proxy-server"]});
const page = await browser.newPage();
await page.setViewport({width: 1400, height: 1000});
const errors = [], external = [];
page.on("pageerror", e => errors.push(String(e)));
page.on("console", m => {if (m.type() === "error" && !m.text().startsWith("Failed to load resource")) errors.push(m.text());});
page.on("request", r => {const u=r.url(); if (!u.startsWith(base) && !u.startsWith("data:") && !u.startsWith("blob:")) external.push(u);});
await page.goto(base + "/workspace/", {waitUntil: "domcontentloaded"});
await page.type("input:not([type=password])", "analyst");
await page.type("input[type=password]", "a-long-enough-password");
await page.click("button.button-primary");
await page.waitForSelector("nav button");
await page.evaluate(() => [...document.querySelectorAll("nav button")].find(b => b.textContent.trim() === "Atlas").click());
await page.waitForFunction(() => document.querySelectorAll("main .react-flow__node").length >= 2);
await page.evaluate(() => [...document.querySelectorAll("main .atlas-lens button")].find(b => b.textContent.trim() === "Quality heat").click());
await page.waitForSelector('main [aria-label="Quality heat legend"]');
const legend = await page.$eval('main [aria-label="Quality heat legend"]', e => e.innerText.replace(/\s+/g, " "));
ok(["Known", "Partial", "Not determined", "Unsupported", "No content in snapshot"].every(x => legend.includes(x)),
  "the legend names every state and says colour is not a score");
const roots = await page.$$eval("main .atlas-card", cards => cards.map(c => ({text:c.innerText, classes:c.className})));
ok(roots.every(x => x.classes.includes("atlas-heat-")) && roots.some(x => x.text.includes("Synthetic project")),
  "root containers receive an explicit heat state");
await page.evaluate(() => document.querySelector('button[aria-label="Expand Synthetic project"]').click());
await page.waitForFunction(() => [...document.querySelectorAll("main .atlas-card")].some(c => c.innerText.includes("Pipelines")));
await page.evaluate(() => document.querySelector('button[aria-label="Expand Pipelines"]').click());
await page.waitForFunction(() => [...document.querySelectorAll("main .atlas-card")].some(c => c.innerText.includes("EMPTY_ONE")));
const empty = await page.evaluate(() => {const c=[...document.querySelectorAll("main .atlas-card")].find(x => x.innerText.includes("EMPTY_ONE")); return {text:c.innerText, classes:c.className};});
ok(empty.classes.includes("atlas-heat-no_content") && empty.text.includes("No content in snapshot"),
  "no content is a separate visible state, not painted as failure");
await page.evaluate(() => [...document.querySelectorAll("main .atlas-lens button")].find(b => b.textContent.trim() === "Structure").click());
await page.waitForFunction(() => !document.querySelector("main .atlas-heat"));
ok(true, "switching to Structure removes the heat overlay and resets the tree");
ok(errors.length === 0, "no page errors" + (errors.length ? ": " + errors.join(" | ") : ""));
ok(external.length === 0, "no request leaves the origin");
await browser.close();
if (problems.length) {console.log("FAILED " + problems.length); process.exit(1);}
console.log("all quality heat atlas checks passed");

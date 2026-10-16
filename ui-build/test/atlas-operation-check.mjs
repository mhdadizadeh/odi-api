// Atlas operation field/expression drill-down check on invented data.
import {createRequire} from "node:module";
const require = createRequire("/opt/mermaid-cli/");
const puppeteer = require("puppeteer");
const base = process.argv[2] || "http://127.0.0.1:8774";
const problems = [];
const ok = (c, w) => {if (!c) problems.push(w); console.log((c ? "PASS " : "FAIL ") + w);};
const browser = await puppeteer.launch({executablePath: "/usr/bin/google-chrome", args:["--no-sandbox","--disable-gpu","--no-proxy-server"]});
const page = await browser.newPage();
await page.setViewport({width:1400,height:1000});
const errors=[], external=[];
page.on("pageerror", e => errors.push(String(e)));
page.on("console", m => {if (m.type()==="error" && !m.text().startsWith("Failed to load resource")) errors.push(m.text());});
page.on("request", r => {const u=r.url(); if (!u.startsWith(base) && !u.startsWith("data:") && !u.startsWith("blob:")) external.push(u);});
await page.goto(base + "/workspace/", {waitUntil:"domcontentloaded"});
await page.type("input:not([type=password])","analyst");
await page.type("input[type=password]","a-long-enough-password");
await page.click("button.button-primary");
await page.waitForSelector("nav button");
await page.evaluate(() => [...document.querySelectorAll("nav button")].find(b=>b.textContent.trim()==="Atlas").click());
for (const name of ["Synthetic project","Pipelines","Daily loads","LOAD_FACT"]) {
  await page.waitForSelector(`button[aria-label="Expand ${name}"]`);
  await page.evaluate(n => document.querySelector(`button[aria-label="Expand ${n}"]`).click(), name);
}
await page.waitForFunction(() => [...document.querySelectorAll("main .atlas-op")].some(c => c.innerText.includes("FACT")), {timeout:20000});
await page.evaluate(() => [...document.querySelectorAll("main .atlas-op .atlas-head")].find(h=>h.innerText.includes("FACT")).click());
await page.waitForSelector("main .atlas-selection");
ok(!(await page.$('main [aria-label="Atlas operation fields and expressions"]')), "operation detail is lazy before the user asks for it");
await page.evaluate(() => [...document.querySelectorAll("main .atlas-selection button")].find(b=>b.textContent.includes("Inspect fields and expressions")).click());
await page.waitForSelector('main [aria-label="Atlas operation fields and expressions"] table');
const detail = await page.$eval('main [aria-label="Atlas operation fields and expressions"]', e=>e.innerText.replace(/\s+/g," "));
ok(detail.includes("AMOUNT") && detail.includes("NOTE") && detail.includes("Only native components linked"),
  "stored fields come from the evidence-linked native component");
await page.waitForSelector('main [aria-label="Atlas original expression"]');
const raw = await page.$eval('main [aria-label="Atlas original expression"]', e=>e.textContent);
const complete = await page.$eval('main [aria-label="Atlas operation fields and expressions"]', e=>e.innerText.replace(/\s+/g," "));
ok(raw === "SRC.ID" && complete.includes("Ordered expression tree"), "the original expression and its ordered tree are available inline");
ok(complete.includes("Field expressions") && !complete.includes("Names create a link"), "expression ownership is explicit and no name-based link is claimed");
ok(errors.length===0, "no page errors" + (errors.length ? ": "+errors.join(" | ") : ""));
ok(external.length===0, "no request leaves the origin");
await browser.close();
if (problems.length) {console.log("FAILED "+problems.length);process.exit(1);}
console.log("all Atlas operation drill-down checks passed");

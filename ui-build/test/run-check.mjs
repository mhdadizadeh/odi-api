// Offline runner for the Playwright-style check functions in this folder (workspace-check.js, browse-check.js,
// advanced-check.js, tour-account-check.js). It drives the system Chrome through the Puppeteer copy that the
// diagram tooling already carries (/opt/mermaid-cli), so no package is downloaded. Only the Page/Locator subset
// those functions use is implemented; locators are strict and auto-waiting like Playwright's.
//   node ui-build/test/run-check.mjs http://127.0.0.1:8781/workspace/ ui-build/test/workspace-check.js --sign-in
// Screenshots go to output/playwright/ under the current directory; run it from a scratch directory.
import { createRequire } from "node:module";
import { mkdirSync, mkdtempSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { tmpdir } from "node:os";
const require = createRequire("/opt/mermaid-cli/");
const puppeteer = require("puppeteer");

const TIMEOUT = 20000;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const norm = (s) => String(s ?? "").replace(/\s+/g, " ").trim();
const matches = (actual, wanted, exact) => wanted instanceof RegExp ? wanted.test(norm(actual))
  : exact ? norm(actual) === norm(wanted) : norm(actual).toLowerCase().includes(norm(wanted).toLowerCase());

// Element scope passes the element first; page scope passes null so both share one signature.
const evalIn = (root, page, fn, arg) => root ? root.evaluateHandle(fn, arg) : page.evaluateHandle(fn, null, arg);

async function handlesFrom(arrayHandle) {
  const props = await arrayHandle.getProperties();
  await arrayHandle.dispose();
  return [...props.values()].map((h) => h.asElement()).filter(Boolean);
}

class Locator {
  constructor(page, steps) { this.page = page; this.steps = steps; }
  #with(step) { return new Locator(this.page, [...this.steps, step]); }
  locator(css) { return this.#with({ kind: "css", css }); }
  getByRole(role, o = {}) { return this.#with({ kind: "role", role, name: o.name, exact: !!o.exact }); }
  getByText(text, o = {}) { return this.#with({ kind: "text", text, exact: !!o.exact }); }
  getByLabel(text, o = {}) { return this.#with({ kind: "label", text, exact: !!o.exact }); }
  first() { return this.#with({ kind: "nth", i: 0 }); }
  last() { return this.#with({ kind: "nth", i: -1 }); }
  nth(i) { return this.#with({ kind: "nth", i }); }
  filter(o = {}) { return this.#with({ kind: "filter", hasText: o.hasText }); }

  // A navigation in progress destroys the execution context; like Playwright, retry instead of failing.
  async resolve() {
    for (let i = 0; ; i++) {
      try { return await this.#resolveOnce(); } catch (e) {
        if (i > 50 || !/context was destroyed|detached|Cannot find context|not attached/i.test(e.message)) throw e;
        await sleep(100);
      }
    }
  }
  async #resolveOnce() {
    const page = this.page.raw;
    let roots = [null];
    for (const s of this.steps) {
      const next = [];
      for (const root of s.kind === "nth" ? [] : roots) {
        const scope = root || page;
        if (s.kind === "css" && s.css === "..") {
          const p = (await root.evaluateHandle((e) => e.parentElement)).asElement(); if (p) next.push(p);
        } else if (s.kind === "css") {
          next.push(...await scope.$$(s.css));
        } else if (s.kind === "role") {
          const byName = s.name !== undefined && s.exact && typeof s.name === "string";
          const q = byName ? `::-p-aria([name=${JSON.stringify(norm(s.name))}][role=${JSON.stringify(s.role)}])`
            : `::-p-aria([role=${JSON.stringify(s.role)}])`;
          for (const h of await scope.$$(q)) {
            if (byName || s.name === undefined) { next.push(h); continue; }
            const ax = await page.accessibility.snapshot({ root: h, interestingOnly: false });
            if (ax && matches(ax.name, s.name, s.exact)) next.push(h);
          }
        } else if (s.kind === "text") {
          next.push(...await handlesFrom(await evalIn(root, page, (r, w) => {
            const base = r && r.nodeType ? r : document.body;
            const want = w.re ? new RegExp(w.re, w.flags) : null;
            const n = (t) => (t || "").replace(/\s+/g, " ").trim();
            const hit = (el) => { const t = n(el.textContent); return want ? want.test(t) : w.exact ? t === n(w.text) : t.toLowerCase().includes(n(w.text).toLowerCase()); };
            const skip = new Set(["SCRIPT", "STYLE", "TEMPLATE", "HEAD", "NOSCRIPT"]);
            const all = [base, ...base.querySelectorAll("*")].filter((e) => !skip.has(e.tagName) && hit(e));
            return all.filter((e) => ![...e.children].some((c) => !skip.has(c.tagName) && hit(c)));
          }, s.text instanceof RegExp ? { re: s.text.source, flags: s.text.flags } : { text: s.text, exact: s.exact })));
        } else if (s.kind === "label") {
          next.push(...await handlesFrom(await evalIn(root, page, (r, w) => {
            const base = r && r.nodeType ? r : document;
            const n = (t) => (t || "").replace(/\s+/g, " ").trim();
            const hit = (t) => w.exact ? n(t) === n(w.text) : n(t).toLowerCase().includes(n(w.text).toLowerCase());
            const out = new Set();
            base.querySelectorAll("[aria-label]").forEach((e) => { if (hit(e.getAttribute("aria-label"))) out.add(e); });
            base.querySelectorAll("[aria-labelledby]").forEach((e) => {
              const t = e.getAttribute("aria-labelledby").split(/\s+/).map((id) => document.getElementById(id)?.textContent || "").join(" ");
              if (hit(t)) out.add(e);
            });
            base.querySelectorAll("label").forEach((l) => { if (hit(l.textContent) && l.control) out.add(l.control); });
            return [...out];
          }, { text: s.text, exact: s.exact })));
        } else if (s.kind === "filter") {
          if (await root.evaluate((e, t) => (e.textContent || "").toLowerCase().includes(String(t).toLowerCase()), s.hasText)) next.push(root);
        }
      }
      if (s.kind === "nth") { const i = s.i < 0 ? roots.length + s.i : s.i; roots = roots[i] ? [roots[i]] : []; continue; }
      roots = next;
    }
    return roots.filter(Boolean);
  }

  async #single(visible) {
    const deadline = Date.now() + TIMEOUT;
    for (;;) {
      const hs = await this.resolve();
      if (hs.length > 1) throw Error(`strict mode violation: ${hs.length} elements for ${JSON.stringify(this.steps)}`);
      if (hs.length === 1 && (!visible || await hs[0].isVisible())) return hs[0];
      if (Date.now() > deadline) throw Error(`timeout waiting for ${JSON.stringify(this.steps)}`);
      await sleep(100);
    }
  }
  async waitFor(o = {}) {
    const state = o.state || "visible", deadline = Date.now() + (o.timeout ?? TIMEOUT);
    for (;;) {
      const hs = await this.resolve();
      if (hs.length > 1 && state !== "detached" && state !== "hidden") throw Error(`strict mode violation: ${hs.length} elements for ${JSON.stringify(this.steps)}`);
      const vis = hs.length === 1 && await hs[0].isVisible();
      if ((state === "visible" && vis) || (state === "attached" && hs.length === 1) ||
          (state === "hidden" && !vis) || (state === "detached" && hs.length === 0)) return;
      if (Date.now() > deadline) throw Error(`timeout waiting for ${state}: ${JSON.stringify(this.steps)}`);
      await sleep(100);
    }
  }
  async count() { return (await this.resolve()).length; }
  async click() { const h = await this.#single(true); await h.scrollIntoView(); await h.click(); }
  async fill(value) {
    const h = await this.#single(true);
    await h.evaluate((e, v) => {
      e.focus();
      const proto = e.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
      Object.getOwnPropertyDescriptor(proto, "value").set.call(e, v);
      e.dispatchEvent(new Event("input", { bubbles: true })); e.dispatchEvent(new Event("change", { bubbles: true }));
    }, value);
  }
  async selectOption(value) {
    const h = await this.#single(true);
    const v = await h.evaluate((e, want) => {
      const o = [...e.options].find((x) => x.value === want) || [...e.options].find((x) => x.label.trim() === want);
      if (!o) throw Error("no option " + want);
      return o.value;
    }, String(value));
    await h.select(v);
  }
  async press(key) { const h = await this.#single(true); await h.focus(); await this.page.raw.keyboard.press(key); }
  async innerText() { return (await this.#single(false)).evaluate((e) => e.innerText); }
  async textContent() { return (await this.#single(false)).evaluate((e) => e.textContent); }
  async inputValue() { return (await this.#single(false)).evaluate((e) => e.value); }
  async getAttribute(name) { return (await this.#single(false)).evaluate((e, n) => e.getAttribute(n), name); }
  async boundingBox() { return (await this.#single(false)).boundingBox(); }
  async isVisible() { const hs = await this.resolve(); return hs.length === 1 && hs[0].isVisible(); }
  async evaluate(fn, arg) { return (await this.#single(false)).evaluate(fn, arg); }
}

function globToRegExp(glob) {
  let re = "";
  for (let i = 0; i < glob.length; i++) {
    const c = glob[i];
    if (c === "*" && glob[i + 1] === "*") { re += ".*"; i++; } else if (c === "*") { re += "[^/]*"; }
    else re += c.replace(/[.+^${}()|[\]\\?]/g, "\\$&");
  }
  return new RegExp("^" + re + "$");
}

class PageShim {
  constructor(raw, browserCdp, downloadDir) {
    this.raw = raw; this.routes = []; this.intercepting = false; this.downloads = [];
    this.keyboard = { press: (k) => raw.keyboard.press(k) };
    this.request = { get: (url) => this.#fetch(url) };
    browserCdp.on("Browser.downloadWillBegin", (e) => this.downloads.push(e));
    this.downloadDir = downloadDir;
  }
  locator(css) { return new Locator(this, [{ kind: "css", css }]); }
  getByRole(role, o) { return new Locator(this, []).getByRole(role, o); }
  getByText(t, o) { return new Locator(this, []).getByText(t, o); }
  getByLabel(t, o) { return new Locator(this, []).getByLabel(t, o); }
  context() { return { route: (g, h) => this.route(g, h), unroute: (g) => this.unroute(g), setOffline: (v) => this.raw.setOfflineMode(v) }; }
  url() { return this.raw.url(); }
  goto(url) { return this.raw.goto(url, { waitUntil: "domcontentloaded" }); }
  reload() { return this.raw.reload({ waitUntil: "domcontentloaded" }); }
  waitForTimeout(ms) { return sleep(ms); }
  evaluate(fn, arg) { return this.raw.evaluate(fn, arg); }
  waitForFunction(fn, arg, o = {}) { return this.raw.waitForFunction(fn, { timeout: o.timeout ?? TIMEOUT }, arg); }
  setViewportSize(s) { return this.raw.setViewport(s); }
  emulateMedia(o = {}) {
    return this.raw.emulateMediaFeatures(o.reducedMotion ? [{ name: "prefers-reduced-motion", value: o.reducedMotion }] : []);
  }
  async screenshot(o = {}) { if (o.path) mkdirSync(dirname(o.path), { recursive: true }); return this.raw.screenshot(o); }
  on(event, cb) {
    if (event === "request") this.raw.on("request", (r) => cb({ url: () => r.url(), method: () => r.method(), postData: () => r.postData() ?? null }));
    else this.raw.on(event, cb);
  }
  async waitForEvent(event) {
    if (event !== "download") throw Error("unsupported event " + event);
    const seen = this.downloads.length, deadline = Date.now() + TIMEOUT;
    while (this.downloads.length === seen) { if (Date.now() > deadline) throw Error("no download"); await sleep(50); }
    const d = this.downloads[seen];
    return { suggestedFilename: () => d.suggestedFilename, url: () => d.url };
  }
  async #fetch(url) {
    const cookies = (await this.raw.cookies(url)).map((c) => c.name + "=" + c.value).join("; ");
    const res = await fetch(url, { headers: { cookie: cookies } });
    const body = Buffer.from(await res.arrayBuffer());
    return { status: () => res.status, headers: () => Object.fromEntries(res.headers), body: async () => body,
      text: async () => body.toString(), json: async () => JSON.parse(body.toString()), _raw: { status: res.status, headers: Object.fromEntries(res.headers), body } };
  }
  async route(glob, handler) {
    this.routes.push({ glob, re: globToRegExp(glob), handler });
    if (this.intercepting) return;
    this.intercepting = true;
    await this.raw.setRequestInterception(true);
    this.raw.on("request", async (r) => {
      const hit = [...this.routes].reverse().find((x) => x.re.test(r.url()));
      if (!hit) return r.continue();
      await hit.handler({
        request: () => ({ url: () => r.url(), method: () => r.method(), postData: () => r.postData() ?? null }),
        continue: () => r.continue(),
        abort: () => r.abort(),
        fulfill: (o) => o.response
          ? r.respond({ status: o.response._raw.status, headers: o.response._raw.headers, body: o.response._raw.body })
          : r.respond({ status: o.status ?? 200, contentType: o.contentType, body: o.body ?? "" }),
      });
    });
  }
  async unroute(glob) { this.routes = this.routes.filter((x) => x.glob !== glob); }
}

const [url, file, ...flags] = process.argv.slice(2);
if (!url || !file) { console.error("usage: run-check.mjs URL CHECK.js [--sign-in]"); process.exit(2); }
const browser = await puppeteer.launch({ executablePath: "/usr/bin/google-chrome", args: ["--no-sandbox", "--disable-gpu", "--no-proxy-server"] });
const downloadDir = mkdtempSync(join(tmpdir(), "odiapi-check-dl-"));
const browserCdp = await browser.target().createCDPSession();
await browserCdp.send("Browser.setDownloadBehavior", { behavior: "allow", downloadPath: downloadDir, eventsEnabled: true });
const raw = await browser.newPage();
await raw.setViewport({ width: 1440, height: 1000 });
const page = new PageShim(raw, browserCdp, downloadDir);
let code = 0;
try {
  await page.goto(url);
  if (flags.includes("--sign-in")) {
    await page.getByRole("textbox", { name: "Username" }).fill("analyst");
    await page.getByRole("textbox", { name: "Password" }).fill("a-long-enough-password");
    await page.getByRole("button", { name: "Sign in", exact: true }).click();
    await page.getByRole("navigation").first().waitFor();
  }
  const fn = new Function("return (" + readFileSync(file, "utf8").trim().replace(/;$/, "") + ")")();
  const result = await fn(page);
  console.log("PASS " + file + " " + JSON.stringify({ passed: result?.passed, errors: result?.errors, counts: result?.counts }));
} catch (e) {
  code = 1;
  console.log("FAIL " + file + ": " + e.message);
} finally {
  await browser.close();
}
process.exit(code);

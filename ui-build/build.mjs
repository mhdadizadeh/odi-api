// Build-time only. Bundles src/graph.jsx and copies the ELK worker into the vendored static directory, then
// writes the licence notice and the VENDOR.json manifest (versions, sha256, npm integrity).
import { build } from "esbuild";
import { createHash } from "node:crypto";
import { cpSync, existsSync, mkdirSync, readFileSync, readdirSync, writeFileSync, rmSync } from "node:fs";
import { dirname, join, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const vendor = resolve(here, "..", "src", "odiapi", "ui", "static", "vendor");
const lock = JSON.parse(readFileSync(join(here, "package-lock.json"), "utf8")).packages;
mkdirSync(vendor, { recursive: true });

const result = await build({
  entryPoints: [join(here, "src", "graph.jsx")], bundle: true, minify: true, format: "iife", target: ["es2020"],
  outfile: join(vendor, "graph.js"), metafile: true, legalComments: "none", jsx: "automatic",
  define: { "process.env.NODE_ENV": '"production"' }, logLevel: "warning",
});

const packages = new Set();
for (const input of Object.keys(result.metafile.inputs)) {
  if (input.includes("node_modules")) {
    const parts = input.split("node_modules/").pop().split("/");
    packages.add(parts[0].startsWith("@") ? parts[0] + "/" + parts[1] : parts[0]);
  }
}
cpSync(join(here, "node_modules", "elkjs", "lib", "elk-worker.min.js"), join(vendor, "elk-worker.min.js"));
packages.add("elkjs");

const licence = (name, file = null) => {
  const dir = join(here, "node_modules", name);
  const candidates = readdirSync(dir).filter((f) => /^licen[cs]e/i.test(f));
  const text = candidates.length ? readFileSync(join(dir, candidates[0]), "utf8") : "(licence file not found)";
  const meta = lock["node_modules/" + name] || {};
  return { name, version: meta.version, license: meta.license || "see text", integrity: meta.integrity, text };
};
const info = [...packages].sort().map((p) => licence(p));
const notice = (list, intro) => intro + "\n\n" + list.map((p) =>
  `==== ${p.name}@${p.version} (${p.license})\nsource: https://registry.npmjs.org/${p.name}/-/${p.name.split("/").pop()}-${p.version}.tgz\n` +
  `integrity: ${p.integrity}\n\n${p.text}\n`).join("\n");
writeFileSync(join(vendor, "graph.LICENSE"), notice(info.filter((p) => p.name !== "elkjs"),
  "Third-party packages bundled into graph.js and graph.css (built from ui-build/ with esbuild)."));
writeFileSync(join(vendor, "elk-worker.LICENSE"), notice(info.filter((p) => p.name === "elkjs"),
  "elk-worker.min.js is the unmodified worker of elkjs (Eclipse Layout Kernel, EPL-2.0). The source of the " +
  "package is available at the registry address below; the layout code of the main bundle uses elkjs/lib/elk-api."));

const sha = (f) => createHash("sha256").update(readFileSync(join(vendor, f))).digest("hex");
const elk = info.find((p) => p.name === "elkjs");
const bundleInfo = info.filter((p) => p.name !== "elkjs");
const manifest = {
  "graph.js": { package: "graph bundle (react, react-dom, @xyflow/react and dependencies)",
    version: bundleInfo.map((p) => `${p.name}@${p.version}`).join(", "), license: [...new Set(bundleInfo.map((p) => p.license))].sort().join(", ") + " (see graph.LICENSE)",
    source: "ui-build/ (npm lockfile pins every package)", sha256: sha("graph.js"),
    purpose: "graph rendering and interaction (ADR 0028)" },
  "graph.css": { package: "@xyflow/react styles", version: "@xyflow/react@" + lock["node_modules/@xyflow/react"].version,
    license: "MIT (see graph.LICENSE)", source: "ui-build/", sha256: sha("graph.css"), purpose: "graph styles (ADR 0028)" },
  "elk-worker.min.js": { package: "elkjs", version: elk.version, license: "EPL-2.0", source:
    `https://registry.npmjs.org/elkjs/-/elkjs-${elk.version}.tgz`, source_integrity: elk.integrity,
    sha256: sha("elk-worker.min.js"), purpose: "graph layout worker (ADR 0028)" },
};
writeFileSync(join(vendor, "VENDOR.json"), JSON.stringify(manifest, null, 1) + "\n");
console.log("built:", Object.keys(manifest).join(", "), "| bundled packages:", [...packages].length);
await import('./build-workspace.mjs');

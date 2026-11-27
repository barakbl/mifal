// Runs the smoke specs. Usage: node harness.mjs <config.json>; writes <outDir>/results.json.
import fs from "node:fs";
import path from "node:path";
import module from "node:module";
import { pathToFileURL } from "node:url";

const cfg = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const libUrl = new URL("./lib.mjs", import.meta.url).href;
module.registerHooks({
  resolve(spec, ctx, next) {
    if (spec === "@mifal/smoke" || spec === "@playwright/test") return { url: libUrl, shortCircuit: true };
    return next(spec, ctx);
  },
});
const lib = await import(libUrl);
const { chromium } = await import(pathToFileURL(cfg.playwrightCore).href);

const results = [];
const slug = (s) => s.replace(/[^A-Za-z0-9._-]+/g, "_").slice(0, 60);
fs.mkdirSync(cfg.outDir, { recursive: true });
const flush = () => fs.writeFileSync(path.join(cfg.outDir, "results.json"), JSON.stringify(results, null, 2));

for (const spec of cfg.specs) {
  lib.setCurrentFile(spec.file);
  try {
    await import(pathToFileURL(spec.file).href + `?t=${Date.now()}`);
  } catch (e) {
    results.push({ kind: spec.kind, name: path.basename(spec.file), status: "error", duration_ms: 0, error: `cannot load spec: ${e.stack || e}` });
  }
}
const kindOf = Object.fromEntries(cfg.specs.map((s) => [s.file, s.kind]));
const baseOrigin = new URL(cfg.baseURL).origin;
let browser;
try {
  if (lib.registry.length) browser = await chromium.launch({ headless: true });
  let index = 0;
for (const t of lib.registry) {
    index += 1;
    const name = `${path.basename(t.file)} › ${t.title}`;
    const kind = kindOf[t.file];
    if (t.skip) { results.push({ kind, name, status: "skipped", duration_ms: 0 }); continue; }
    const dir = path.join(cfg.outDir, `${String(index).padStart(3, "0")}-${slug(`${kind}-${name}`)}`);
    fs.mkdirSync(dir, { recursive: true });
    const harPath = path.join(dir, "har.json");
    const started = Date.now();
    const blocked = [];
    const ctx = await browser.newContext({
      baseURL: cfg.baseURL,
      storageState: cfg.storageState || undefined,
      recordHar: { path: harPath },
      viewport: { width: 1280, height: 800 },
    });
    await ctx.route("**/*", (route) => {
      const u = route.request().url();
      let ok = /^(data|blob|about):/.test(u);
      try { ok = ok || new URL(u).origin === baseOrigin; } catch { /* not a URL */ }
      if (ok) return route.continue();
      blocked.push(u);
      return route.abort("blockedbyclient");
    });
    await ctx.tracing.start({ screenshots: true, snapshots: true, sources: false });
    const page = await ctx.newPage();
    const fixtures = { page, context: ctx, baseURL: cfg.baseURL, toggle: cfg.toggle, request: ctx.request };
    let status = "pass", error;
    let timer;
    try {
      await Promise.race([
        t.fn(fixtures),
        new Promise((_, rej) => { timer = setTimeout(() => rej(Object.assign(new Error(`test timed out after ${cfg.testTimeoutMs} ms`), { timeout: true })), cfg.testTimeoutMs); }),
      ]);
      if (blocked.length) throw new Error(`request to a foreign origin was blocked: ${blocked[0]}`);
    } catch (e) {
      status = e && e.timeout ? "timeout" : "fail";
      error = String((e && e.stack) || e).slice(0, 4000);
    } finally { clearTimeout(timer); }
    const r = { kind, name, status, duration_ms: Date.now() - started };
    if (error) r.error = error;
    if (status !== "pass") {
      const rel = (f) => path.relative(cfg.outDir, f);
      try { await ctx.pages()[0]?.screenshot({ path: path.join(dir, "screenshot.png"), timeout: 5000 }); r.screenshot = rel(path.join(dir, "screenshot.png")); } catch { /* page is gone */ }
      try { await ctx.tracing.stop({ path: path.join(dir, "trace.zip") }); r.trace = rel(path.join(dir, "trace.zip")); } catch { /* no trace */ }
      await ctx.close().catch(() => {});
      if (fs.existsSync(harPath)) r.har = rel(harPath);
    } else {
      await ctx.tracing.stop().catch(() => {});
      await ctx.close().catch(() => {});
      fs.rmSync(dir, { recursive: true, force: true });
    }
    results.push(r);
    flush();
  }
} finally {
  flush();
  await browser?.close().catch(() => {});
}
process.exit(0);

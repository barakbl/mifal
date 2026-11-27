// The API smoke specs import: `import { test, expect } from "@mifal/smoke"` (also accepted: "@playwright/test").
// Runs under the Node bundled with Playwright's Python driver, so the service needs no Node of its own.

export const registry = [];
let currentFile = "";
export const setCurrentFile = (f) => { currentFile = f; };

function add(title, fn, skip = false) {
  registry.push({ file: currentFile, title, fn, skip });
}
export function test(title, fn) { add(title, fn); }
test.skip = (title, fn) => add(title, fn, true);
test.describe = (_name, fn) => { fn(); };

const POLL_MS = 5000;

async function poll(fn, what) {
  const end = Date.now() + POLL_MS;
  let last;
  for (;;) {
    try {
      const r = await fn();
      if (r === true) return;
      last = r;
    } catch (e) { last = e.message; }
    if (Date.now() > end) throw new Error(`expected ${what}${last !== undefined && last !== false ? ` (got ${String(last).slice(0, 200)})` : ""}`);
    await new Promise((r) => setTimeout(r, 100));
  }
}

const matches = (got, want) => (want instanceof RegExp ? want.test(got) : got === want);
const contains = (got, want) => (want instanceof RegExp ? want.test(got) : String(got).includes(want));
const isLocator = (v) => v && typeof v.isVisible === "function" && typeof v.textContent === "function";
const isPage = (v) => v && typeof v.goto === "function" && typeof v.url === "function";

function deepEqual(a, b) { return JSON.stringify(a) === JSON.stringify(b); }

export function expect(actual) {
  const make = (neg) => {
    const check = (ok, msg) => { if (ok === neg) throw new Error(`expected ${neg ? "not " : ""}${msg}`); };
    const poller = async (fn, msg) => {
      if (!neg) return poll(fn, msg);
      const end = Date.now() + POLL_MS;
      while (Date.now() < end) { if ((await fn().catch(() => false)) !== true) return; await new Promise((r) => setTimeout(r, 100)); }
      throw new Error(`expected not ${msg}`);
    };
    return {
      toBe: (v) => check(Object.is(actual, v), `${JSON.stringify(actual)} to be ${JSON.stringify(v)}`),
      toEqual: (v) => check(deepEqual(actual, v), `${JSON.stringify(actual)} to equal ${JSON.stringify(v)}`),
      toContain: (v) => check(actual != null && actual.includes(v), `${JSON.stringify(actual)} to contain ${JSON.stringify(v)}`),
      toMatch: (re) => check(re.test(actual), `${JSON.stringify(actual)} to match ${re}`),
      toBeTruthy: () => check(!!actual, `${JSON.stringify(actual)} to be truthy`),
      toBeFalsy: () => check(!actual, `${JSON.stringify(actual)} to be falsy`),
      toBeVisible: () => poller(async () => (await actual.isVisible()) === true, "element to be visible"),
      toBeHidden: () => poller(async () => (await actual.isVisible()) === false, "element to be hidden"),
      toHaveText: (w) => poller(async () => { const t = (await actual.textContent()) ?? ""; return matches(t.trim(), w) || t; }, `element to have text ${w}`),
      toContainText: (w) => poller(async () => { const t = (await actual.textContent()) ?? ""; return contains(t, w) || t; }, `element to contain text ${w}`),
      toHaveURL: (w) => poller(async () => matches(actual.url(), w) || actual.url(), `page to have URL ${w}`),
      toHaveTitle: (w) => poller(async () => { const t = await actual.title(); return matches(t, w) || t; }, `page to have title ${w}`),
      toHaveCount: (n) => poller(async () => { const c = await actual.count(); return c === n || c; }, `locator to have count ${n}`),
    };
  };
  const e = make(false);
  e.not = make(true);
  void isLocator; void isPage;
  return e;
}

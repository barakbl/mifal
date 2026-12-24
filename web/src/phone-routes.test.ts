// mifal: guard
import fs from 'node:fs'
import path from 'node:path'
import { describe, expect, it } from 'vitest'
import { routerPatterns } from './test/router-patterns'

// #735: the phone audit (web/e2e/phone-audit.spec.ts) visits every page of the router. A new route in App.tsx that is
// not in web/e2e/phone-routes.json fails here, naming the route; an entry whose route is gone fails too.
const app = fs.readFileSync(path.join(__dirname, 'App.tsx'), 'utf8')
const list = JSON.parse(fs.readFileSync(path.join(__dirname, '../e2e/phone-routes.json'), 'utf8')) as {
  routes: { pattern: string; url: string; area: string; featureDirs: string[]; redirect?: boolean; opens?: { label: string; click: string[]; expect?: string; below?: number; from?: number }[]; noOpens?: string }[]
}

describe('phone audit route list', () => {
  const patterns = routerPatterns(app)

  it('reads the router (a sanity floor, so a changed App.tsx shape does not pass an empty list)', () => {
    expect(patterns.length).toBeGreaterThan(30)
    expect(patterns).toContain('/r/:repo/w/:workflow')
    expect(patterns).toContain('*')
  })

  it('has every route of the router', () => {
    const have = new Set(list.routes.map((r) => r.pattern))
    const missing = patterns.filter((p) => !have.has(p))
    expect(missing, `routes missing from web/e2e/phone-routes.json: ${missing.join(', ')}. Add them (docs/phone-audit.md).`).toEqual([])
  })

  it('has no route that is gone', () => {
    const real = new Set(patterns)
    const gone = list.routes.map((r) => r.pattern).filter((p) => !real.has(p))
    expect(gone, `routes in phone-routes.json that App.tsx no longer has: ${gone.join(', ')}`).toEqual([])
  })

  it('has one entry per pattern, each with a url and an area', () => {
    const seen = list.routes.map((r) => r.pattern)
    expect(new Set(seen).size).toBe(seen.length)
    for (const r of list.routes) {
      expect(r.url.startsWith('/'), r.pattern).toBe(true)
      expect(['board', 'run', 'inbox-daily', 'design-studio', 'settings', 'rest'], r.pattern).toContain(r.area)
    }
  })

  it('names, for every page that is not a redirect, the dialogs, sheets and menus its buttons open, or why there are none (#1376)', () => {
    const bare = list.routes.filter((r) => !r.redirect && !(r.opens && r.opens.length > 0) && !r.noOpens).map((r) => r.pattern)
    expect(bare, `routes with neither "opens" nor "noOpens" in web/e2e/phone-routes.json: ${bare.join(', ')}. List what the page's main buttons open (docs/phone-audit.md, "Open things too").`).toEqual([])
    const both = list.routes.filter((r) => r.opens && r.opens.length > 0 && r.noOpens).map((r) => r.pattern)
    expect(both, `routes with both "opens" and "noOpens": ${both.join(', ')}`).toEqual([])
  })

  it('has well-formed opens: a label, selectors to click, and a reason for each page without any', () => {
    for (const r of list.routes) {
      if (r.noOpens !== undefined) expect(r.noOpens.trim().length, `${r.pattern}: noOpens needs a reason`).toBeGreaterThan(10)
      const labels = (r.opens ?? []).map((o) => o.label)
      expect(new Set(labels).size, `${r.pattern}: two opens share a label`).toBe(labels.length)
      for (const o of r.opens ?? []) {
        expect(o.label.trim().length, r.pattern).toBeGreaterThan(0)
        expect(o.click.length, `${r.pattern} / ${o.label}: nothing to click`).toBeGreaterThan(0)
        expect(o.click.every((c) => c.trim().length > 0), `${r.pattern} / ${o.label}`).toBe(true)
      }
    }
  })

  it('points featureDirs at folders that exist', () => {
    for (const r of list.routes) for (const d of r.featureDirs) expect(fs.existsSync(path.join(__dirname, '../..', d)), `${r.pattern}: ${d}`).toBe(true)
  })

  it('has known failures only for routes in the list (no dead entries such as "*")', () => {
    const known = JSON.parse(fs.readFileSync(path.join(__dirname, '../e2e/phone-audit-known.json'), 'utf8')) as { known: { route: string }[] }
    const have = new Set(list.routes.map((r) => r.pattern))
    const dead = known.known.map((k) => k.route).filter((r) => !have.has(r))
    expect(dead, `phone-audit-known.json routes not in phone-routes.json: ${[...new Set(dead)].join(', ')}`).toEqual([])
  })
})

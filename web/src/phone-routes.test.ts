// mifal: guard
import fs from 'node:fs'
import path from 'node:path'
import { describe, expect, it } from 'vitest'

// #735: the phone audit (web/e2e/phone-audit.spec.ts) visits every page of the router. A new route in App.tsx that is
// not in web/e2e/phone-routes.json fails here, naming the route; an entry whose route is gone fails too.
const app = fs.readFileSync(path.join(__dirname, 'App.tsx'), 'utf8')
const list = JSON.parse(fs.readFileSync(path.join(__dirname, '../e2e/phone-routes.json'), 'utf8')) as {
  routes: { pattern: string; url: string; area: string; featureDirs: string[] }[]
}

/** The router's route patterns, read from the `path:` fields of the `createBrowserRouter` call in App.tsx. */
function routerPatterns(source: string): string[] {
  const start = source.indexOf('createBrowserRouter(')
  const out: string[] = []
  let inRepo = false
  for (const line of source.slice(start).split('\n')) {
    if (/pre-multi-repo URLs/.test(line)) inRepo = false
    if (/\bindex: true\b/.test(line) && inRepo) out.push('/r/:repo')
    const m = /\bpath: '([^']+)'/.exec(line)
    if (!m) continue
    const p = m[1]
    if (p === '/r/:repo') { inRepo = true; out.push(p); continue }
    out.push(inRepo ? `/r/:repo/${p}` : p)
  }
  return out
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

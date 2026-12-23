// mifal: guard
// @vitest-environment node
import fs from 'node:fs'
import path from 'node:path'
import { parseSync } from 'vite'
import { describe, expect, it } from 'vitest'
import { routerPatterns } from './test/router-patterns'

// #1379: "Open Triage" led to /r/<repo>/triage and "Net #N" to /net, two pages the router does not have (Page not found), and no test
// noticed. This reads the links written in web/src (`to=`, `href=`, `navigate(...)`, `repoPath(repo, ...)` with a text or template
// literal) and fails, with file, line and address, for one that no route of App.tsx matches. The `*` routes do not count as a match.
// A link built in a way this cannot read (a variable, a call) is skipped, not failed.

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Node = Record<string, any>
const HOLE = '\u0000'

/** An address as a list of alternatives, each a list of text pieces and HOLE marks; null when it cannot be read. */
function read(node: Node | null | undefined): string[][] | null {
  if (!node) return null
  switch (node.type) {
    case 'Literal': return typeof node.value === 'string' ? [[node.value]] : null
    case 'ParenthesizedExpression': case 'TSAsExpression': case 'TSNonNullExpression': case 'TSSatisfiesExpression': return read(node.expression)
    case 'ConditionalExpression': {
      const a = read(node.consequent)
      const b = read(node.alternate)
      return a && b ? [...a, ...b] : null
    }
    case 'LogicalExpression': {
      if (node.operator === '&&') return read(node.right)
      const a = read(node.left)
      const b = read(node.right)
      return a && b ? [...a, ...b] : null
    }
    case 'CallExpression': return node.callee?.type === 'Identifier' && node.callee.name === 'repoPath' ? repoPathParts(node) : null
    case 'TemplateLiteral': {
      let alts: string[][] = [[]]
      node.quasis.forEach((q: Node, i: number) => {
        alts = alts.map((a) => [...a, q.value.cooked ?? q.value.raw])
        const expr = node.expressions[i] as Node | undefined
        if (!expr) return
        const inner = read(expr)
        // A readable inner address (a repoPath call, a literal) is spliced in; anything else is a hole.
        alts = inner ? alts.flatMap((a) => inner.map((p) => [...a, ...p])) : alts.map((a) => [...a, HOLE])
      })
      return alts
    }
    default: return null
  }
}

/** `repoPath(repo, sub)` is `/r/<repo>` + sub (a `/` is added when sub lacks it; none or '' is the repo root). */
function repoPathParts(call: Node): string[][] | null {
  if (call.arguments.length < 2) return [['/r/', HOLE]]
  const subs = read(call.arguments[1])
  if (!subs) return null
  return subs.map((s) => {
    const first = s.find((x) => x !== '')
    return first === undefined || first.startsWith('/') ? ['/r/', HOLE, ...s] : ['/r/', HOLE, '/', ...s]
  })
}

/** The route segments an address stands for ('*' = any one segment), or null when it is not a page address to check. */
function segmentsOf(parts: string[]): string[] | null {
  let text = parts.join('')
  const cut = text.search(/[?#]/)
  if (cut >= 0) text = text.slice(0, cut)
  if (!text.startsWith('/') || text.startsWith('//')) return null
  if (text === '/api' || text.startsWith('/api/')) return null
  const segs = text.split('/').slice(1)
  while (segs.length > 0 && segs[segs.length - 1] === '') segs.pop()
  const out: string[] = []
  for (const s of segs) {
    if (s.startsWith(HOLE) && s.replaceAll(HOLE, '') !== '') return null // a hole at the start of a word: unreadable
    if (s.replaceAll(HOLE, '') === '') { out.push('*'); continue } // the whole segment is a hole
    if (s.endsWith(HOLE)) { out.push(s.replace(/\u0000+$/, '')); continue } // a suffix glued on ("/triage${query}")
    if (s.includes(HOLE)) return null
    out.push(s)
  }
  if (out.length > 0 && /\.[A-Za-z0-9]+$/.test(out[out.length - 1])) return null // a file
  return out
}

function matches(segs: string[], pattern: string): boolean {
  const p = pattern.split('/').filter(Boolean)
  const optional = p.length > 0 && p[p.length - 1].startsWith(':') && p[p.length - 1].endsWith('?')
  for (const want of optional ? [p, p.slice(0, -1)] : [p]) {
    if (want.length === segs.length && want.every((w, i) => segs[i] === '*' || w.startsWith(':') || w === segs[i])) return true
  }
  return false
}

/** The links of one source that match no route. `links` counts the readable ones. */
export function deadLinks(file: string, source: string, routes: string[]): { links: number; dead: string[] } {
  const ast = parseSync(file, source, { lang: file.endsWith('x') ? 'tsx' : 'ts' }).program as Node
  const seen = new Set<string>()
  const dead: string[] = []
  let links = 0
  const line = (offset: number) => source.slice(0, offset).split('\n').length
  const check = (node: Node | null | undefined) => {
    const alts = read(node)
    if (!alts || !node) return
    for (const parts of alts) {
      const segs = segmentsOf(parts)
      if (!segs) continue
      const shown = parts.join('').replaceAll(HOLE, '${…}')
      const key = `${line(node.start)} ${shown}`
      if (seen.has(key)) continue
      seen.add(key)
      links++
      if (!routes.some((r) => matches(segs, r))) dead.push(`${file}:${line(node.start)} ${shown}`)
    }
  }
  const walk = (n: unknown) => {
    if (Array.isArray(n)) { n.forEach(walk); return }
    if (!n || typeof n !== 'object') return
    const node = n as Node
    if (node.type === 'JSXAttribute' && node.name?.type === 'JSXIdentifier' && (node.name.name === 'to' || node.name.name === 'href')) {
      check(node.value?.type === 'JSXExpressionContainer' ? node.value.expression : node.value)
    } else if (node.type === 'CallExpression' && node.callee?.type === 'Identifier') {
      if (node.callee.name === 'navigate') check(node.arguments[0])
      else if (node.callee.name === 'repoPath') check(node)
    }
    for (const v of Object.values(node)) if (v && typeof v === 'object') walk(v)
  }
  walk(ast.body)
  return { links, dead }
}

const SRC = __dirname
function sources(dir: string): string[] {
  return fs.readdirSync(dir, { withFileTypes: true }).flatMap((e) => {
    const p = path.join(dir, e.name)
    if (e.isDirectory()) return p === path.join(SRC, 'test') ? [] : sources(p)
    return /\.tsx?$/.test(e.name) && !/\.test\.tsx?$/.test(e.name) ? [p] : []
  })
}

const patterns = routerPatterns(fs.readFileSync(path.join(SRC, 'App.tsx'), 'utf8'))
// `*` and `/r/:repo/*` match everything, which is the "Page not found" the guard is there to catch.
const routes = patterns.filter((p) => !p.endsWith('*'))

describe('links point at pages of the router (#1379)', () => {
  it('has no link in web/src that matches no route', () => {
    let links = 0
    const dead: string[] = []
    for (const f of sources(SRC)) {
      const r = deadLinks(path.relative(path.join(SRC, '..'), f), fs.readFileSync(f, 'utf8'), routes)
      links += r.links
      dead.push(...r.dead)
    }
    expect(links, 'the guard read too few links: did the link syntax or the reader change?').toBeGreaterThan(100)
    expect(dead, `links to a page the router does not have (App.tsx), as file:line address:\n${dead.join('\n')}\n`).toEqual([])
  })

  it('reads the router, without the catch-all routes', () => {
    expect(routes.length).toBeGreaterThan(30)
    expect(routes).toContain('/r/:repo/net')
    expect(routes).not.toContain('*')
    expect(routes).not.toContain('/r/:repo/*')
  })

  it('fails on a link no route matches, naming file, line and address', () => {
    const src = [
      "import { repoPath } from '@/lib/repo'",
      "navigate(repoPath(repo, '/triage'));",
      'const a = <Link to="/r/x/triage">a</Link>;',
      'const b = <Link to="/net">b</Link>;',
    ].join('\n')
    const { dead } = deadLinks('x.tsx', src, routes)
    expect(dead).toEqual(['x.tsx:2 /r/${…}/triage', 'x.tsx:3 /r/x/triage', 'x.tsx:4 /net'])
  })

  it('passes good links and skips what it cannot read', () => {
    const src = [
      'const a = <Link to={`/triage?repo=${encodeURIComponent(r)}`}>a</Link>',
      'const b = <a href={`${repoPath(r, "/settings")}#env`}>b</a>',
      'const c = repoPath(r, `/net/${n}`)',
      'const d = <Link to={link}>d</Link>',
      'const e = <a href="/api/x">e</a>',
      'const f = <a href="https://example.com/nope">f</a>',
      'const g = <a href="/files/logo.png">g</a>',
      'navigate(`/${page}`);',
      'navigate(`/triage${query}`);',
      'navigate(back ?? "/triage");',
    ].join('\n')
    const r = deadLinks('x.tsx', src, routes)
    expect(r.dead).toEqual([])
    expect(r.links).toBeGreaterThanOrEqual(6)
  })
})

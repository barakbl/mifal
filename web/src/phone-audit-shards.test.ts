// @vitest-environment node
// mifal: guard
import { execFileSync } from 'node:child_process'
import fs from 'node:fs'
import path from 'node:path'
import { describe, expect, it } from 'vitest'

// #1481: the WebKit phone audit runs in 3 parallel parts (`--shard=i/3` in .github/workflows/ci.yml). Together the parts must
// run exactly the tests of one unsharded run, each once: a part that is dropped or a shard count that no longer matches the
// parts would silently skip pages. The lists come from `playwright test --list`; the reporter is overridden because the audit's
// own reporter deletes the results folder when it begins.
const webDir = path.join(__dirname, '..')
const ci = fs.readFileSync(path.join(webDir, '..', '.github', 'workflows', 'ci.yml'), 'utf8')
const WEBKIT = ['--project=phone-audit-webkit', '--project=phone-audit-webkit-rules']

interface Spec { file: string; line: number; title: string; tests: { projectName: string }[] }
interface Suite { title?: string; suites?: Suite[]; specs?: Spec[] }

function listTests(...extra: string[]): string[] {
  const out = execFileSync('npx', ['playwright', 'test', '--list', '--reporter=json', ...extra], {
    cwd: webDir, encoding: 'utf8', maxBuffer: 64 * 1024 * 1024, stdio: ['ignore', 'pipe', 'ignore'],
  })
  const ids: string[] = []
  const walk = (s: Suite, trail: string) => {
    const here = [trail, s.title].filter(Boolean).join(' > ')
    for (const spec of s.specs ?? []) for (const t of spec.tests) ids.push(`${t.projectName} | ${here} > ${spec.title} | ${spec.file}:${spec.line}`)
    ;(s.suites ?? []).forEach((c) => walk(c, here))
  }
  ;((JSON.parse(out) as { suites: Suite[] }).suites ?? []).forEach((s) => walk(s, ''))
  return ids
}

// the `shard` of every WebKit part of the audit job's matrix
const shards = [...ci.matchAll(/engine: webkit[^}\n]*shard: "--shard=(\d+)\/(\d+)"/g)].map((m) => ({ index: Number(m[1]), total: Number(m[2]) }))

describe('the WebKit phone audit parts', () => {
  it('are the shards 1..N of the same count, one job each', () => {
    expect(shards.length).toBeGreaterThanOrEqual(3)
    expect(shards.map((s) => s.index)).toEqual(shards.map((_, i) => i + 1))
    expect(new Set(shards.map((s) => s.total))).toEqual(new Set([shards.length]))
  })

  it('run exactly the tests of one unsharded run, none twice', () => {
    const all = listTests(...WEBKIT)
    expect(all.length).toBeGreaterThan(100) // a sanity floor: an empty list would pass the comparison below
    const parts = shards.map((s) => listTests(...WEBKIT, `--shard=${s.index}/${s.total}`))
    const union = parts.flat()
    expect(new Set(union).size).toBe(union.length)
    expect([...union].sort()).toEqual([...all].sort())
    for (const part of parts) expect(part.length).toBeGreaterThan(0)
  }, 90_000)
})

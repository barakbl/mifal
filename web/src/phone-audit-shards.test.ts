// @vitest-environment node
// mifal: guard
import { execFileSync } from 'node:child_process'
import fs from 'node:fs'
import path from 'node:path'
import { describe, expect, it } from 'vitest'

// #1481: the WebKit phone audit runs in 3 parallel parts (the matrix of .github/workflows/ci.yml), one iPhone size each
// (`PHONE_AUDIT_SIZES`), the rules' tests with part 1. Playwright's `--shard` is not used: it cuts phone-audit.spec.ts into
// chunks of its listed tests, which would leave a part with no audit test, so no report and a failed `phone-audit`. Together the
// parts must run exactly the tests of one unsharded WebKit run (without the Chromium sizes and the desktop picture, which WebKit skips), each once,
// and every part must hold audit tests. The lists come from `playwright test --list`; the reporter is overridden because the
// audit's own reporter deletes the results folder when it begins.
const webDir = path.join(__dirname, '..')
const ci = fs.readFileSync(path.join(webDir, '..', '.github', 'workflows', 'ci.yml'), 'utf8')
const WEBKIT = ['--project=phone-audit-webkit', '--project=phone-audit-webkit-rules']

interface Spec { file: string; line: number; title: string; tests: { projectName: string }[] }
interface Suite { title?: string; suites?: Suite[]; specs?: Spec[] }

function listTests(env: Record<string, string>, ...extra: string[]): string[] {
  const out = execFileSync('npx', ['playwright', 'test', '--list', '--reporter=json', ...extra], {
    cwd: webDir, env: { ...process.env, ...env }, encoding: 'utf8', maxBuffer: 64 * 1024 * 1024, stdio: ['ignore', 'pipe', 'ignore'],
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

// every WebKit part of the audit job's matrix: its projects and its sizes
const parts = [...ci.matchAll(/- \{name: webkit \d+,[^}\n]*projects: "([^"]*)", sizes: "([^"]*)"\}/g)].map((m) => ({ projects: m[1].split(' ').filter(Boolean), sizes: m[2] }))
const AUDIT = 'phone-audit.spec.ts'
const CHROMIUM_SIZES = /phone-audit\.spec\.ts > (360|390|768|desktop) (light|dark) > /

describe('the WebKit phone audit parts', () => {
  it('are three, each with its own size, and the rules in one only', () => {
    expect(parts.length).toBe(3)
    expect(parts.map((p) => p.sizes)).toEqual(['iphone-closed', 'iphone-open', 'iphone-open-portrait'])
    expect(parts.filter((p) => p.projects.includes('--project=phone-audit-webkit-rules')).length).toBe(1)
  })

  it('run exactly the tests of one unsharded run, none twice, and every part holds audit tests', () => {
    const all = listTests({}, ...WEBKIT).filter((id) => !CHROMIUM_SIZES.test(id))
    expect(all.length).toBeGreaterThan(100) // a sanity floor: an empty list would pass the comparison below
    const lists = parts.map((p) => listTests({ PHONE_AUDIT_SIZES: p.sizes }, ...p.projects))
    const union = lists.flat()
    expect(new Set(union).size).toBe(union.length)
    expect([...union].sort()).toEqual([...all].sort())
    // the reporter writes a report only when it sees an audit test: a part without one fails `phone-audit`
    for (const l of lists) expect(l.some((id) => id.includes(AUDIT))).toBe(true)
  }, 90_000)
})

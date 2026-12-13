// #750: `mifal phone-audit --route ... --sizes ... --themes ... --out DIR` (what a run does for its UI reviewers) makes the
// shots in `DIR/<area>/`, each small enough for an agent to open, on its own port and home (this e2e server keeps running).
import { execFileSync } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { expect, test } from '@playwright/test'

const MAX_BYTES = 600 * 1024

test('a run-style phone audit writes small shots of the asked route into the out folder', async () => {
  test.setTimeout(300_000)
  const out = fs.mkdtempSync(path.join(os.tmpdir(), 'mifal-phone-shots-'))
  try {
    const server = path.resolve(process.cwd(), '../server')
    // the exit code is 1 when a page has a violation that is not in the known list: the shots are there anyway
    try {
      execFileSync('uv', ['run', 'mifal', 'phone-audit', '--route', '/r/:repo', '--sizes', '360', '--themes', 'light', '--out', out, '--no-open', '--web-dir', process.cwd()], {
        cwd: server, stdio: 'pipe', timeout: 280_000,
      })
    } catch { /* judged below by what was written */ }
    const shots = () => fs.readdirSync(path.join(out, 'board')).filter((f) => /^r-repo-360-light\.(png|jpg)$/.test(f))
    await expect.poll(() => (fs.existsSync(path.join(out, 'board')) ? shots().length : 0), { timeout: 10_000 }).toBe(1)
    const file = path.join(out, 'board', shots()[0])
    expect(fs.statSync(file).size).toBeLessThanOrEqual(MAX_BYTES)
    expect(fs.existsSync(path.join(out, 'report.json'))).toBe(true)
  } finally {
    fs.rmSync(out, { recursive: true, force: true })
  }
})

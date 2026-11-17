import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { execFileSync } from 'node:child_process'

export const E2E_PORT = 8790
export const E2E_PROJECT = path.join(os.tmpdir(), 'mifal-e2e-project')

// Playwright evaluates the config (webServer command) before globalSetup, but
// webServer starts after globalSetup, so wiping + initialising here is safe.
export default async function globalSetup() {
  fs.rmSync(E2E_PROJECT, { recursive: true, force: true })
  fs.mkdirSync(E2E_PROJECT, { recursive: true })
  try {
    execFileSync('uv', ['run', 'mifal', 'init', '--project', E2E_PROJECT], {
      cwd: path.resolve(process.cwd(), '../server'),
      stdio: 'ignore',
    })
  } catch {
    // `mifal ui` seeds on startup as well; init here is best effort.
  }
}

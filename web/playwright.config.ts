import { defineConfig, devices } from '@playwright/test'
import path from 'node:path'
import { E2E_AGENT, E2E_BRAIN_DIR, E2E_CLAUDE_DIR, E2E_HOME, E2E_PORT, E2E_TOGGLES_DB, E2E_TOGGLES_PORT, E2E_TOGGLES_TOKEN } from './e2e/global-setup'

const webDist = path.resolve(process.cwd(), 'dist')
// `mifal phone-audit --url ...`: audit a running app instead of the throwaway e2e server (no seed, no ratchet)
const liveUrl = process.env.PHONE_AUDIT_URL
// `mifal phone-audit --out DIR` (a run's before/after shots): the toggles server is not needed by any phone route
const shotsOnly = !!process.env.PHONE_AUDIT_OUT

export default defineConfig({
  testDir: './e2e',
  fullyParallel: true,
  // One shared server runs real (fake-agent) git work for every spec: 3 workers keep its API responsive.
  // A mifal step sets PLAYWRIGHT_WORKERS (its share of the machine, #1348); a repo's own setting is this very line.
  workers: Number(process.env.PLAYWRIGHT_WORKERS) || (process.env.CI ? 2 : 3),
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 2 : 0,
  reporter: [['list'], ['html', { open: 'never' }], ['./e2e/phone-audit-reporter.ts']],
  use: {
    baseURL: liveUrl ?? `http://127.0.0.1:${E2E_PORT}`,
    trace: 'on-first-retry',
    screenshot: 'only-on-failure',
  },
  webServer: liveUrl ? [] : [
  {
    // Build the UI, then serve it from a fresh isolated home with two registered repos.
    command: `node e2e/prepare.ts && npm run build && cd ../server && uv run mifal serve --home "${E2E_HOME}" --no-open --port ${E2E_PORT}`,
    url: `http://127.0.0.1:${E2E_PORT}/api/health`,
    env: {
      MIFAL_WEB_DIST: webDist,
      MIFAL_FAKE: '1',
      MIFAL_HOME: E2E_HOME,
      // memory notes (Knowledge → Approve to memory) go to a tmp dir under the e2e root, never to ~/.claude
      MIFAL_CLAUDE_DIR: E2E_CLAUDE_DIR,
      // the brain vault of the e2e server, never ~/dev/mifal/.mifal/brain
      MIFAL_BRAIN_DIR: E2E_BRAIN_DIR,
      MIFAL_FAKE_AGENT: E2E_AGENT,
      MIFAL_POLL_INTERVAL_S: '1',
      // the e2e server runs without the owner key (docs/security.md); its owner flow is tested in the server and vitest tests
      MIFAL_OWNER_KEY: 'off',
      // a sub-ticket stacks on a reviewed blocker at once, not after the 15 minutes of production (stacked-umbrella.spec.ts)
      MIFAL_STACK_WAIT_S: '0',
      MIFAL_TOGGLES_E2E_ADMIN_TOKEN: E2E_TOGGLES_TOKEN,
    },
    reuseExistingServer: !!process.env.E2E_REUSE,
    timeout: 240_000,
    stdout: 'ignore',
    stderr: 'ignore',
  },
  ...(shotsOnly ? [] : [{
    // The fake service beta's toggles live on: the reference module on SQLite, seeded (never a real server).
    command: `mkdir -p "${path.dirname(E2E_TOGGLES_DB)}" && rm -f "${E2E_TOGGLES_DB}" && cd ../server && uv run python tests/fake_toggle_service.py ${E2E_TOGGLES_PORT} "${E2E_TOGGLES_DB}"`,
    url: `http://127.0.0.1:${E2E_TOGGLES_PORT}/__mifal/toggles`, // 401 without the token still means "up"
    reuseExistingServer: !!process.env.E2E_REUSE,
    timeout: 120_000,
    stdout: 'ignore' as const,
    stderr: 'ignore' as const,
  }]),
  ],
  projects: [
    {
      name: 'desktop-chromium',
      use: { ...devices['Desktop Chrome'], viewport: { width: 1440, height: 900 } },
      testIgnore: /(mobile(-multirepo|-review|-phase6|-keyboard|-hints|-overflow|-daily)?|site|touch-targets|phone-audit|phone-audit-selftest|phone-fold)\.spec\.ts/,
    },
    {
      // The phone audit (docs/phone-audit.md): sizes and themes are set per test; CI runs it on web PRs.
      name: 'phone-audit',
      use: { ...devices['Desktop Chrome'] },
      testMatch: /phone-audit\.spec\.ts/,
      retries: 0,
    },
    {
      // The same audit in WebKit, Safari's engine: the iPhone sizes (phone-audit.spec.ts skips the others).
      // Needs `npx playwright install webkit`; CI runs it as a second, parallel job.
      name: 'phone-audit-webkit',
      use: { ...devices['Desktop Safari'] },
      testMatch: /phone-audit\.spec\.ts/,
      retries: 0,
    },
    {
      // The rules' self-test and the fold test (WebKit). They run against the fake seed, so `mifal phone-audit` leaves them out; the WebKit CI job adds this project.
      name: 'phone-audit-webkit-rules',
      use: { ...devices['Desktop Safari'] },
      testMatch: [/phone-audit-selftest\.spec\.ts/, /phone-fold\.spec\.ts/],
      retries: 0,
    },
    {
      name: 'mobile',
      use: { ...devices['Pixel 7'] },
      testMatch: [/mobile\.spec\.ts/, /theme\.spec\.ts/, /workflows-page\.spec\.ts/, /(^|\/)board\.spec\.ts/, /(^|\/)dashboard\.spec\.ts/, /whiteboard\.spec\.ts/, /merge-queue\.spec\.ts/, /onboarding\.spec\.ts/, /mobile-multirepo\.spec\.ts/, /mobile-review\.spec\.ts/, /mobile-phase6\.spec\.ts/, /mobile-keyboard\.spec\.ts/, /mobile-hints\.spec\.ts/, /mobile-overflow\.spec\.ts/, /mobile-daily\.spec\.ts/, /toggles\.spec\.ts/, /autonomous-steps\.spec\.ts/, /site\.spec\.ts/, /touch-targets\.spec\.ts/],
    },
  ],
})

import { defineConfig, devices } from '@playwright/test'
import path from 'node:path'
import { E2E_AGENT, E2E_FAKE_GITHUB, E2E_PROJECT, E2E_PORT } from './e2e/global-setup'

const webDist = path.resolve(process.cwd(), 'dist')

export default defineConfig({
  testDir: './e2e',
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 2 : 0,
  reporter: [['list'], ['html', { open: 'never' }]],
  use: {
    baseURL: `http://127.0.0.1:${E2E_PORT}`,
    trace: 'on-first-retry',
    screenshot: 'only-on-failure',
  },
  webServer: {
    // Build the UI, then serve it from a fresh isolated backend project.
    command: `node e2e/prepare.ts && npm run build && cd ../server && uv run mifal ui --project "${E2E_PROJECT}" --no-open --port ${E2E_PORT}`,
    url: `http://127.0.0.1:${E2E_PORT}/api/health`,
    env: {
      MIFAL_WEB_DIST: webDist,
      MIFAL_FAKE: '1',
      MIFAL_FAKE_GITHUB: E2E_FAKE_GITHUB,
      MIFAL_FAKE_AGENT: E2E_AGENT,
      MIFAL_POLL_INTERVAL_S: '1',
    },
    reuseExistingServer: false,
    timeout: 240_000,
    stdout: 'pipe',
    stderr: 'pipe',
  },
  projects: [
    {
      name: 'desktop-chromium',
      use: { ...devices['Desktop Chrome'], viewport: { width: 1440, height: 900 } },
      testIgnore: /mobile\.spec\.ts/,
    },
    {
      name: 'mobile',
      use: { ...devices['Pixel 7'] },
      testMatch: [/mobile\.spec\.ts/, /theme\.spec\.ts/, /factories\.spec\.ts/, /board\.spec\.ts/, /onboarding\.spec\.ts/],
    },
  ],
})

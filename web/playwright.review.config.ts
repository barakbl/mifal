import { defineConfig, devices } from '@playwright/test'

// The review bar of a published demo (server/src/mifal/seeds/design-kit/review.js): static pages, so no mifal backend.
export default defineConfig({
  testDir: './e2e-review',
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  retries: 0,
  reporter: [['list']],
  projects: [{ name: 'review', use: { ...devices['Desktop Chrome'], viewport: { width: 1280, height: 800 } } }],
})

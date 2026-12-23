// Auto approval (#1356, docs/brain.md §3): the Knowledge page with a judge's sentence on a pending note, the dropped list
// with "Let it in anyway", and the Settings row. The brain view is answered from the page (`page.route`) so the state is
// exact. Checked at 390 px and desktop, light and dark: no sideways scroll, the buttons reach 44 px on the phone.
import { expect, test, type Page, type Route } from '@playwright/test'
import { pnote, view } from '../src/features/knowledge/testData'
import { rp } from './helpers'

const json = (route: Route, body: unknown) => route.fulfill({ status: 200, json: body })
const NOW = new Date().toISOString()
const AUTO = view(
  [pnote({ judge: { reason: 'A decision that is not an answer of yours, so it waits for you whatever the code says.' } })],
  {
    approval: 'auto',
    auto_merged: [{ id: 'repos/acme/widgets/gotchas/retired-one', path: 'repos/acme/widgets/retired/one.md', title: 'Run one test with the long fixture name that wraps on a phone', kind: 'test-howto', merged_at: NOW, retired: true }],
    dropped: [
      { id: 'v-1a2b', path: 'repos/acme/widgets/gotchas/uv.md', title: 'Run uv sync first, then run the tests with the very long command that does not fit', kind: 'environment', code: 'duplicate', reason: 'Another note already says this: Setup of the test environment.', change: 'added', dropped_at: NOW },
      { id: 'v-3c4d', path: 'repos/acme/widgets/gotchas/old.md', title: 'Retire the old fixture note', kind: 'test-howto', code: 'wrong', reason: 'It is still right.', change: 'retire', dropped_at: NOW },
    ],
  },
)

async function stub(page: Page) {
  await page.route((u) => u.pathname === '/api/repos/alpha/brain', (r) => json(r, AUTO))
}

async function noSideways(page: Page, label: string) {
  const wide = await page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth)
  expect(wide, `${label} scrolls sideways`).toBe(false)
}

for (const [name, size] of [['390', { width: 390, height: 780 }], ['desktop', { width: 1280, height: 860 }]] as const) {
  for (const theme of ['light', 'dark'] as const) {
    test(`Knowledge in Auto at ${name}, ${theme}`, async ({ page }) => {
      await page.setViewportSize(size)
      await page.emulateMedia({ colorScheme: theme })
      await stub(page)
      await page.goto(rp('/knowledge'))
      await page.evaluate((t) => { document.documentElement.classList.toggle('dark', t === 'dark') }, theme)
      await expect(page.getByTestId('approval-mode')).toContainText('A judge reads each new note against the code.')
      await expect(page.getByTestId('judge-unsure')).toContainText('The judge is not sure:')
      const dropped = page.getByTestId('brain-dropped')
      await expect(dropped).toContainText('Dropped by the judge (2, last 7 days)')
      await expect(dropped.getByTestId('dropped-code').first()).toBeVisible()
      const button = dropped.getByTestId('dropped-let-in').first()
      await expect(button).toBeVisible()
      if (size.width < 500) expect((await button.boundingBox())?.height ?? 0).toBeGreaterThanOrEqual(44)
      await noSideways(page, `knowledge ${name} ${theme}`)
    })
  }
}

for (const [name, size] of [['390', { width: 390, height: 780 }], ['desktop', { width: 1280, height: 860 }]] as const) {
  for (const theme of ['light', 'dark'] as const) {
    test(`Settings offers the judge at ${name}, ${theme}`, async ({ page }, info) => {
      await page.setViewportSize(size)
      await page.emulateMedia({ colorScheme: theme })
      await page.goto(rp('/settings'))
      await page.evaluate((t) => { document.documentElement.classList.toggle('dark', t === 'dark') }, theme)
      const row = page.getByTestId('row-brain-approval')
      await expect(row).toBeVisible()
      await row.getByTestId('settings-brain-approval').click()
      await expect(page.getByRole('option', { name: 'Only when the judge is not sure' })).toBeVisible()
      await noSideways(page, `settings ${name} ${theme}`)
      await page.screenshot({ path: info.outputPath(`settings-${name}-${theme}.png`) })
    })
  }
}

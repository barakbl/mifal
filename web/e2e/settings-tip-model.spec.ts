import { expect, test } from '@playwright/test'
import { noHorizontalScroll, rp } from './helpers'

// #1350: the effort tip and the model tip on the repo Settings page: one comparison at a time, at 390 px and on desktop,
// light and dark. Nothing is saved: the form is discarded at the end.
const VIEWPORTS = [
  { name: '390 px', size: { width: 390, height: 844 }, mobile: true },
  { name: 'desktop', size: { width: 1280, height: 800 }, mobile: false },
] as const

for (const vp of VIEWPORTS) {
  for (const theme of ['light', 'dark'] as const) {
    test.describe(`model tip row, ${vp.name}, ${theme}`, () => {
      test.use({ viewport: vp.size, hasTouch: vp.mobile, isMobile: vp.mobile, colorScheme: theme })

      test('Compare of the model tip is off while the effort tip is on Compare, and the row says why', async ({ page }, testInfo) => {
        await page.goto(rp('/settings'))
        await page.evaluate((t) => { document.documentElement.classList.toggle('dark', t === 'dark') }, theme)
        const effort = page.getByTestId('settings-tip-effort')
        const model = page.getByTestId('settings-tip-model')
        await model.scrollIntoViewIfNeeded()
        await expect(model).toBeVisible()
        await expect(page.getByTestId('row-tip-model-conflict')).toHaveCount(0)

        await effort.click()
        await page.getByRole('option', { name: 'Compare' }).click()
        await expect(page.getByRole('listbox')).toHaveCount(0)  // the effort list has closed
        const why = page.getByTestId('row-tip-model-conflict')
        await expect(why).toBeVisible()
        await expect(why).toContainText('Only one comparison at a time')
        expect(await noHorizontalScroll(page)).toBe(true)
        await testInfo.attach(`tip-rows-${vp.name}-${theme}`, { body: await page.screenshot({ fullPage: true }), contentType: 'image/png' })

        await model.click()
        await expect(page.getByRole('option', { name: 'Compare' })).toHaveAttribute('aria-disabled', 'true')
        await expect(page.getByRole('option', { name: 'On' })).not.toHaveAttribute('aria-disabled', 'true')
        await page.keyboard.press('Escape')
        await expect(page.getByRole('listbox')).toHaveCount(0)

        await page.getByTestId('settings-discard').click()
        await expect(page.getByTestId('row-tip-model-conflict')).toHaveCount(0)
      })
    })
  }
}

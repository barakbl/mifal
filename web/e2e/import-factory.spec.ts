import { test, expect } from '@playwright/test'
import { api, createFactory, deleteFactory, rp, uniqueName } from './helpers'

// Imports an alpha factory into beta through the UI (menu on the factories page).
test.describe('import factory', () => {
  test.skip(({ isMobile }) => isMobile, 'desktop')

  test('copies a factory from alpha into beta, with a new name', async ({ page, request }) => {
    const source = await createFactory(request, 'template', 'imp', 'alpha')
    const target = uniqueName('imported')
    try {
      await page.goto(rp('/factories', 'beta'))
      await expect(page.getByTestId('new-factory-button')).toBeVisible()
      await page.getByTestId('factories-menu').click()
      await page.getByTestId('import-factory-menu-item').click()
      await expect(page.getByTestId('import-form')).toBeVisible()

      // source repo: pick alpha (beta itself is not offered)
      await page.getByTestId('import-repo').click()
      await expect(page.getByRole('option', { name: /beta/ })).toHaveCount(0)
      await page.getByRole('option', { name: /alpha/ }).click()
      await page.getByTestId('import-factory').click()
      await page.getByRole('option', { name: source, exact: true }).click()
      await page.getByTestId('import-name').fill(target)
      await page.getByTestId('import-submit').click()

      // lands in beta's editor (or the list) with the imported factory present
      await expect.poll(async () => (await request.get(`${api('beta')}/factories/${target}`)).status()).toBe(200)
      const imported = await (await request.get(`${api('beta')}/factories/${target}`)).json()
      const orig = await (await request.get(`${api('alpha')}/factories/${source}`)).json()
      expect(imported.factory.nodes.length).toBe(orig.factory.nodes.length)
      expect(imported.import_skipped ?? []).toEqual([])
      // alpha untouched; the name is not taken in alpha
      expect((await request.get(`${api('alpha')}/factories/${target}`)).status()).toBe(404)
    } finally {
      await deleteFactory(request, source, 'alpha')
      await deleteFactory(request, target, 'beta')
    }
  })

  test('a name that already exists in the target is refused inline', async ({ page }) => {
    await page.goto(rp('/factories', 'beta'))
    await page.getByTestId('factories-menu').click()
    await page.getByTestId('import-factory-menu-item').click()
    await page.getByTestId('import-repo').click()
    await page.getByRole('option', { name: /alpha/ }).click()
    await page.getByTestId('import-factory').click()
    await page.getByRole('option', { name: 'default', exact: true }).click()
    await page.getByTestId('import-name').fill('default')
    await expect(page.getByTestId('import-submit')).toBeDisabled()
  })
})

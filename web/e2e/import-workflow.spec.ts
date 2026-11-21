import { test, expect } from '@playwright/test'
import { api, createWorkflow, deleteWorkflow, rp, uniqueName, workflowDetail } from './helpers'

// Imports an alpha workflow into beta through the UI (menu on the workflows page).
test.describe('import workflow', () => {
  test.skip(({ isMobile }) => isMobile, 'desktop')

  test('copies a workflow from alpha into beta, with a new name', async ({ page, request }) => {
    const source = await createWorkflow(request, 'template', 'imp', 'alpha')
    const target = uniqueName('imported')
    try {
      await page.goto(rp('/workflows', 'beta'))
      await expect(page.getByTestId('new-workflow-button')).toBeVisible()
      await page.getByTestId('workflows-menu').click()
      await page.getByTestId('import-workflow-menu-item').click()
      await expect(page.getByTestId('import-form')).toBeVisible()

      // source repo: pick alpha (beta itself is not offered)
      await page.getByTestId('import-repo').click()
      await expect(page.getByRole('option', { name: /beta/ })).toHaveCount(0)
      await page.getByRole('option', { name: /alpha/ }).click()
      await page.getByTestId('import-workflow').click()
      await page.getByRole('option', { name: new RegExp(source) }).click()
      await page.getByTestId('import-name').fill(target)
      await page.getByTestId('import-submit').click()

      await expect(page).toHaveURL(new RegExp(`/r/beta/workflows/${target.toLowerCase()}$`))
      const imported = await workflowDetail(request, target.toLowerCase(), 'beta')
      const orig = await workflowDetail(request, source, 'alpha')
      expect(imported.latest!.nodes.length).toBe(orig.latest!.nodes.length)
      expect(imported.latest_version).toBe(1)
      expect(imported.meta.active_version).toBeNull()
      expect((await request.get(`${api('alpha')}/workflows/${target.toLowerCase()}`)).status()).toBe(404)
    } finally {
      await deleteWorkflow(request, source, 'alpha')
      await deleteWorkflow(request, target.toLowerCase(), 'beta')
    }
  })

  test('a name that already exists in the target is refused inline', async ({ page }) => {
    await page.goto(rp('/workflows', 'beta'))
    await page.getByTestId('workflows-menu').click()
    await page.getByTestId('import-workflow-menu-item').click()
    await page.getByTestId('import-repo').click()
    await page.getByRole('option', { name: /alpha/ }).click()
    await page.getByTestId('import-workflow').click()
    await page.getByRole('option', { name: /Development/ }).click()
    await page.getByTestId('import-name').fill('default')
    await expect(page.getByTestId('import-submit')).toBeDisabled()
  })
})

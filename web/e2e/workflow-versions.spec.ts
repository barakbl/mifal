import { test, expect, type Page } from '@playwright/test'
import { createWorkflow, deleteWorkflow, expectNodeCount, nodeCount, openEditor, setActive, workflowDetail } from './helpers'

test.describe('workflow versions', () => {
  test.skip(({ isMobile }) => isMobile, 'desktop')

  async function openVersionMenu(page: Page) {
    await page.getByTestId('version-menu').click()
    await expect(page.getByTestId('version-popover')).toBeVisible()
  }

  test('edit, autosave a draft, publish v2 with a note and activate it; the version menu shows v2 active', async ({ page, request }) => {
    const id = await createWorkflow(request, 'template', 'ver')
    try {
      await setActive(request, id, 1)
      await openEditor(page, id)
      await expect(page.getByTestId('version-menu')).toContainText(/v1.*active/i)
      const before = await nodeCount(page)
      await page.getByTestId('palette-item-end').click()
      await expectNodeCount(page, before + 1)
      await expect.poll(async () => (await workflowDetail(request, id)).has_draft, { timeout: 10_000 }).toBe(true)
      await expect(page.getByTestId('version-menu')).toContainText(/draft/i)

      await page.getByTestId('publish-button').click()
      await expect(page.getByTestId('publish-dialog')).toBeVisible()
      await expect(page.getByTestId('publish-activate')).toBeChecked() // the workflow is active
      await page.getByTestId('publish-note').fill('Added an end node')
      await page.getByTestId('publish-submit').click()
      await expect(page.getByTestId('publish-dialog')).toHaveCount(0)

      await expect(page.getByTestId('version-menu')).toContainText(/v2.*active/i)
      const d = await workflowDetail(request, id)
      expect(d.latest_version).toBe(2)
      expect(d.meta.active_version).toBe(2)
      expect(d.has_draft).toBe(false)
      await openVersionMenu(page)
      await expect(page.getByTestId('version-item-2').getByTestId('version-active-badge')).toBeVisible()
      await expect(page.getByTestId('version-item-1').getByTestId('version-active-badge')).toHaveCount(0)
      await expect(page.getByTestId('version-item-2')).toContainText('Added an end node')
      await expect(page.getByTestId('version-item-draft')).toHaveCount(0)
    } finally {
      await deleteWorkflow(request, id)
    }
  })

  test('open v1 read-only, compare with the active version, restore it to the draft, publish without activating', async ({ page, request }) => {
    const id = await createWorkflow(request, 'template', 'ver')
    try {
      await setActive(request, id, 1)
      await openEditor(page, id)
      const base = await nodeCount(page)
      await page.getByTestId('palette-item-end').click()
      await expectNodeCount(page, base + 1)
      await page.getByTestId('publish-button').click()
      await page.getByTestId('publish-submit').click() // activate stays checked: v2 active
      await expect(page.getByTestId('publish-dialog')).toHaveCount(0)
      await expect(page.getByTestId('version-menu')).toContainText(/v2.*active/i)

      // v1 opens read-only
      await openVersionMenu(page)
      await page.getByTestId('version-item-1').click()
      await expect(page).toHaveURL(/\?v=1$/)
      await expect(page.getByTestId('view-banner')).toContainText('v1')
      await expectNodeCount(page, base)
      await expect(page.getByTestId('publish-button')).toHaveCount(0) // read-only: nothing to publish
      await expect(page.getByTestId('activate-version')).toBeVisible()

      // compare with the active version (v2): one node differs
      await page.getByTestId('compare-toggle').click()
      await expect(page.getByTestId('compare-panel')).toBeVisible()
      await expect(page.getByTestId('compare-summary')).toContainText(/1 removed/)
      await page.getByTestId('compare-summary').click() // expand the list of changes
      await expect(page.locator('[data-testid="compare-row"][data-mark="removed"]')).toHaveCount(1)

      // restore v1 into the draft
      await page.getByTestId('restore-version').click()
      await page.getByTestId('restore-confirm').click({ timeout: 2_000 }).catch(() => {}) // only asked when a draft exists
      await expect(page).not.toHaveURL(/\?v=/)
      await expectNodeCount(page, base)
      await expect(page.getByTestId('version-menu')).toContainText(/draft/i)
      await expect.poll(async () => (await workflowDetail(request, id)).has_draft, { timeout: 10_000 }).toBe(true)
      expect((await workflowDetail(request, id)).draft!.nodes).toHaveLength(base)

      // publish v3 without activating: v2 stays active
      await page.getByTestId('publish-button').click()
      await page.getByTestId('publish-activate').uncheck()
      await page.getByTestId('publish-note').fill('Back to v1 content')
      await page.getByTestId('publish-submit').click()
      await expect(page.getByTestId('publish-dialog')).toHaveCount(0)
      const d = await workflowDetail(request, id)
      expect(d.latest_version).toBe(3)
      expect(d.meta.active_version).toBe(2)
      await expect(page.getByTestId('version-menu')).toContainText(/v3/)
      await expect(page.getByTestId('version-menu')).not.toContainText(/active/i)
    } finally {
      await deleteWorkflow(request, id)
    }
  })

  test('Activate vN from the read-only banner switches the active version', async ({ page, request }) => {
    const id = await createWorkflow(request, 'template', 'ver')
    try {
      await setActive(request, id, 1)
      await openEditor(page, id)
      await page.getByTestId('palette-item-end').click()
      await page.getByTestId('publish-button').click()
      await page.getByTestId('publish-submit').click()
      await expect(page.getByTestId('publish-dialog')).toHaveCount(0)
      expect((await workflowDetail(request, id)).meta.active_version).toBe(2)

      await openVersionMenu(page)
      await page.getByTestId('version-item-1').click()
      await page.getByTestId('activate-version').click()
      await expect.poll(async () => (await workflowDetail(request, id)).meta.active_version).toBe(1)
      await page.getByTestId('back-to-draft').click()
      await expect(page).not.toHaveURL(/\?v=/)
    } finally {
      await deleteWorkflow(request, id)
    }
  })
})

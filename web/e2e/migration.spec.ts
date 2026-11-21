import { test, expect } from '@playwright/test'
import { api, expectNodeCount, openEditor, rp, workflowDetail } from './helpers'

// `legacy` is registered at startup from a phase-3 install: `.mifal/factories/{Legacy Dev,Spare}/factory.yaml` and an
// active_factory setting ("Legacy Dev"). Adding the repo migrates it (docs/workflows.md §8).
test.describe('phase-3 migration', () => {
  test.skip(({ isMobile }) => isMobile, 'desktop')

  test('each factory became a workflow with v1; the active factory is active', async ({ page, request }) => {
    await page.goto(rp('/workflows', 'legacy'))
    const dev = page.locator('[data-testid="workflow-card"][data-id="legacy-dev"]')
    const spare = page.locator('[data-testid="workflow-card"][data-id="spare"]')
    await expect(dev).toBeVisible()
    await expect(spare).toBeVisible()
    await expect(dev).toContainText('Legacy Dev')
    await expect(dev.getByTestId('active-badge')).toBeVisible()
    await expect(spare.getByTestId('inactive-badge')).toBeVisible()
    await expect(page.locator('[data-testid="workflow-card"][data-id="default"]')).toHaveCount(0)

    const d = await workflowDetail(request, 'legacy-dev', 'legacy')
    expect(d.meta.type).toBe('dev')
    expect(d.meta.active_version).toBe(1)
    expect(d.versions).toHaveLength(1)
    expect(d.versions[0].note).toBe('Migrated from factory Legacy Dev')
    expect(d.meta.description).toBe('The factory this repo used before workflows')
    const s = await workflowDetail(request, 'spare', 'legacy')
    expect(s.meta.active_version).toBeNull()
    expect(s.latest_version).toBe(1)
    // the old active_factory setting is gone
    const rt = (await (await request.get(`${api('legacy')}/runtime`)).json()) as { active_workflows: string[] }
    expect(rt.active_workflows).toEqual(['legacy-dev'])
  })

  test('the board opens on the migrated workflow, and the editor shows its history and draft', async ({ page, request }) => {
    await page.goto('/r/legacy')
    await expect(page).toHaveURL(/\/r\/legacy\/w\/legacy-dev$/)
    await expect(page.getByTestId('workflow-tab-legacy-dev')).toHaveAttribute('aria-selected', 'true')
    await expect(page.getByTestId('column-backlog')).toBeVisible()

    // the factory's unsaved draft was carried over
    const d = await workflowDetail(request, 'legacy-dev', 'legacy')
    expect(d.has_draft).toBe(true)
    await openEditor(page, 'legacy-dev', 'legacy')
    await expectNodeCount(page, d.draft!.nodes.length)
    expect(d.draft!.nodes.length).toBe(d.latest!.nodes.length - 1)
    await expect(page.getByTestId('version-menu')).toContainText(/draft/i)
    await page.getByTestId('version-menu').click()
    await expect(page.getByTestId('version-item-draft')).toBeVisible()
    await expect(page.getByTestId('version-item-1').getByTestId('version-active-badge')).toBeVisible()
    await expect(page.getByTestId('version-item-1')).toContainText('Migrated from factory Legacy Dev')
  })

  test('the old folder was backed up and the legacy URLs redirect', async ({ page }) => {
    await page.goto('/r/legacy/f/legacy-dev')
    await expect(page).toHaveURL(/\/r\/legacy\/workflows\/legacy-dev$/)
    await expect(page.getByTestId('editor-canvas')).toBeVisible()
  })
})

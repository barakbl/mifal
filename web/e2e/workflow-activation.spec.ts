import { expect, test } from '@playwright/test'
import { createWorkflow, deleteWorkflow, nodes, openEditor, api, rp, workflowDetail } from './helpers'

// Activation per workflow. These run on beta, whose `default` stays active for the other specs.
test.describe.configure({ mode: 'serial' })

test.describe('workflow activation', () => {
  test('the active workflow shows its badge and sorts first', async ({ page }) => {
    await page.goto(rp('/workflows', 'beta'))
    const card = page.locator('[data-testid="workflow-card"][data-id="default"]')
    await expect(card).toBeVisible()
    await expect(card.getByTestId('active-badge')).toBeVisible()
    await expect(page.getByTestId('active-workflows-line')).toContainText(/1 active/)
    await expect(page.getByTestId('workflow-card').first()).toHaveAttribute('data-id', 'default')
  })

  test('activating an invalid workflow lists the problems and changes nothing', async ({ page, request }) => {
    const id = await createWorkflow(request, 'template', 'bad', 'beta')
    try {
      // publish a version with a dangling check node (invalid) without activating
      await openEditor(page, id, 'beta')
      await page.getByTestId('palette-item-check').click()
      await page.getByTestId('publish-button').click()
      await page.getByTestId('publish-submit').click()
      await expect(page.getByTestId('publish-dialog')).toHaveCount(0)

      await page.goto(rp('/workflows', 'beta'))
      const card = page.locator(`[data-testid="workflow-card"][data-id="${id}"]`)
      await card.getByTestId('workflow-card-menu').click()
      await page.getByTestId('menu-activate').click()
      const dialog = page.getByTestId('activation-issues-dialog')
      await expect(dialog).toBeVisible()
      await expect(dialog.getByTestId('activation-issue').first()).toBeVisible()
      await expect(card.getByTestId('active-badge')).toHaveCount(0)
      expect((await workflowDetail(request, id, 'beta')).meta.active_version).toBeNull()
      await page.keyboard.press('Escape')
      await expect(dialog).toHaveCount(0)

      // publishing with "Activate now" is refused the same way, and nothing is written
      await openEditor(page, id, 'beta')
      await page.getByTestId('palette-item-end').click()
      await page.getByTestId('publish-button').click()
      await page.getByTestId('publish-activate').check()
      await page.getByTestId('publish-submit').click()
      await expect(page.getByTestId('publish-error')).toBeVisible()
      expect((await workflowDetail(request, id, 'beta')).latest_version).toBe(2) // v3 was not written
    } finally {
      await deleteWorkflow(request, id, 'beta')
    }
  })

  test('the editor activates the latest version of an inactive workflow (and it appears as a tab)', async ({ page, request }) => {
    const id = await createWorkflow(request, 'template', 'act', 'beta')
    try {
      await openEditor(page, id, 'beta')
      await expect(page.getByTestId('version-menu')).not.toContainText(/active/i)
      await page.getByTestId('overflow-menu').click()
      await page.getByTestId('activate-latest-menu').click()
      await expect(page.getByTestId('version-menu')).toContainText(/v1.*active/i)
      expect((await workflowDetail(request, id, 'beta')).meta.active_version).toBe(1)
      await page.goto(rp('', 'beta') + `/w/${id}`)
      await expect(page.getByTestId(`workflow-tab-${id}`)).toHaveAttribute('aria-selected', 'true')
    } finally {
      await deleteWorkflow(request, id, 'beta')
    }
  })

  test('start node: PR feedback target is editable and published', async ({ page, request }) => {
    const id = await createWorkflow(request, 'template', 'fb', 'beta')
    try {
      const detail = await workflowDetail(request, id, 'beta')
      const start = detail.latest!.nodes.find((n) => n.type === 'start') as { id: string; feedback_target?: string }
      const agents = detail.latest!.nodes.filter((n) => n.type === 'agent')
      const target = agents.find((a) => a.id !== start.feedback_target)!
      await openEditor(page, id, 'beta')
      await expect(nodes(page).first()).toBeVisible()
      await page.getByTestId(`node-${start.id}`).click()
      const select = page.getByTestId('inspector-feedback-target')
      await select.click()
      await page.getByRole('option', { name: target.name }).click()
      await expect(select).toContainText(target.name)
      await page.getByTestId('publish-button').click()
      await page.getByTestId('publish-submit').click()
      await expect(page.getByTestId('publish-dialog')).toHaveCount(0)
      const v2 = await (await request.get(`${api('beta')}/workflows/${id}/versions/2`)).json()
      expect(v2.graph.nodes.find((n: { type: string }) => n.type === 'start').feedback_target).toBe(target.id)
    } finally {
      await deleteWorkflow(request, id, 'beta')
    }
  })
})

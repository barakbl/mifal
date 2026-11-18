import { expect, test, type APIRequestContext } from '@playwright/test'
import { createFactory, deleteFactory, nodes, openEditor } from './helpers'

// Activation is a single global switch: run these one after another.
test.describe.configure({ mode: 'serial' })

async function activeFactory(request: APIRequestContext) {
  const res = await request.get('/api/runtime')
  return ((await res.json()) as { active_factory: string | null }).active_factory
}

test.describe('active factory', () => {
  test('set default as active from the card menu and see the badge', async ({ page, request }) => {
    await page.goto('/factories')
    const card = page.locator('[data-testid="factory-card"][data-name="default"]')
    await expect(card).toBeVisible()
    if ((await activeFactory(request)) !== 'default') {
      await card.getByTestId('factory-card-menu').click()
      await page.getByRole('menuitem', { name: /set as active/i }).click()
      await expect(page.getByText(/default is now the active factory/i)).toBeVisible()
    }
    await expect(card.getByTestId('active-badge')).toBeVisible()
    await expect(page.getByTestId('active-factory-line')).toContainText('default')
    expect(await activeFactory(request)).toBe('default')
    // the active one sorts first
    await expect(page.getByTestId('factory-card').first()).toHaveAttribute('data-name', 'default')
  })

  test('activating an invalid factory lists the problems', async ({ page, request }) => {
    const name = await createFactory(request, 'empty', 'bad')
    const before = await activeFactory(request)
    try {
      await page.goto('/factories')
      const card = page.locator(`[data-testid="factory-card"][data-name="${name}"]`)
      await card.getByTestId('factory-card-menu').click()
      await page.getByRole('menuitem', { name: /set as active/i }).click()
      const dialog = page.getByTestId('activation-issues-dialog')
      await expect(dialog).toBeVisible()
      await expect(dialog.getByTestId('activation-issue').first()).toBeVisible()
      await expect(dialog).toContainText(/start/i)
      await expect(card.getByTestId('active-badge')).toHaveCount(0)
      expect(await activeFactory(request)).toBe(before)
      await dialog.getByRole('button', { name: 'Close' }).click()
      await expect(dialog).toHaveCount(0)
    } finally {
      await deleteFactory(request, name)
    }
  })

  test('editor shows the Active badge and offers activation for another factory', async ({ page, request }) => {
    const name = await createFactory(request, 'template', 'act')
    try {
      await openEditor(page, 'default')
      if ((await activeFactory(request)) === 'default') await expect(page.getByTestId('editor-topbar').getByTestId('active-badge')).toBeVisible()

      await openEditor(page, name)
      await expect(page.getByTestId('editor-topbar').getByTestId('active-badge')).toHaveCount(0)
      await page.getByTestId('overflow-menu').click()
      await page.getByTestId('set-active-menu').click()
      await expect(page.getByTestId('editor-topbar').getByTestId('active-badge')).toBeVisible()
      expect(await activeFactory(request)).toBe(name)
    } finally {
      await request.put('/api/runtime/active-factory', { data: { name: 'default' } })
      await deleteFactory(request, name)
    }
  })

  test('unsaved changes: activation offers Save and activate', async ({ page, request }) => {
    const name = await createFactory(request, 'template', 'dirty')
    try {
      await openEditor(page, name)
      // make a harmless edit: rename the factory description
      await page.getByTestId('editor-canvas').click({ position: { x: 5, y: 5 } })
      await page.getByTestId('inspector-description').fill('edited')
      await expect(page.getByTestId('save-status')).toHaveAttribute('data-status', /dirty|draft/)
      await page.getByTestId('overflow-menu').click()
      await page.getByTestId('set-active-menu').click()
      await expect(page.getByTestId('activate-confirm-dialog')).toBeVisible()
      await page.getByTestId('save-activate-button').click()
      await expect(page.getByTestId('editor-topbar').getByTestId('active-badge')).toBeVisible()
      expect(await activeFactory(request)).toBe(name)
      const saved = await (await request.get(`/api/factories/${name}`)).json()
      expect(saved.factory.description).toBe('edited')
    } finally {
      await request.put('/api/runtime/active-factory', { data: { name: 'default' } })
      await deleteFactory(request, name)
    }
  })

  test('start node: PR feedback target is editable and saved', async ({ page, request }) => {
    const name = await createFactory(request, 'template', 'fb')
    try {
      const detail = await (await request.get(`/api/factories/${name}`)).json()
      const start = detail.factory.nodes.find((n: { type: string }) => n.type === 'start')
      const agents = detail.factory.nodes.filter((n: { type: string }) => n.type === 'agent')
      // the seeded template may already point somewhere: pick a different agent
      const target = agents.find((a: { id: string }) => a.id !== start.feedback_target)
      await openEditor(page, name)
      await expect(nodes(page).first()).toBeVisible()
      await page.getByTestId(`node-${start.id}`).click()
      const select = page.getByTestId('inspector-feedback-target')
      await expect(select).toContainText(/Default \(second agent\)|\w/)
      await select.click()
      await page.getByRole('option', { name: target.name }).click()
      await expect(select).toContainText(target.name)
      await page.getByTestId('save-button').click()
      await expect.poll(async () => {
        const d = await (await request.get(`/api/factories/${name}`)).json()
        return d.factory.nodes.find((n: { type: string }) => n.type === 'start').feedback_target
      }).toBe(target.id)
    } finally {
      await deleteFactory(request, name)
    }
  })
})

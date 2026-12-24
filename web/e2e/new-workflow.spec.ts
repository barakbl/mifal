import { test, expect } from '@playwright/test'
import { api, createWorkflow, deleteWorkflow, rp, uniqueName, workflowDetail, devTemplateNodes } from './helpers'

test.describe('new workflow dialog', () => {
  test.skip(({ isMobile }) => isMobile, 'desktop')

  test('a new inline type (icon + color) is created and selected; the workflow lands in the editor', async ({ page, request }) => {
    const name = uniqueName('nw').toLowerCase()
    const typeName = uniqueName('ty')
    const typeId = typeName.toLowerCase()
    await page.goto(rp('/workflows'))
    await page.getByTestId('new-workflow-button').click()
    await page.getByTestId('new-workflow-name').fill(name)
    await page.getByTestId('new-workflow-description').fill('Has its own type')
    await page.getByTestId('new-workflow-type').click()
    await page.getByTestId('type-option-new').click()
    await expect(page.getByTestId('new-type-form')).toBeVisible()
    await page.getByTestId('new-type-name').fill(typeName)
    await page.getByTestId('type-icon-rocket').click()
    await page.getByTestId('type-color-violet').click()
    await page.getByTestId('new-type-create').click()
    await expect(page.getByTestId('new-type-form')).toHaveCount(0)
    await expect(page.getByTestId('new-workflow-type')).toContainText(typeName)
    // a custom type has no template: the dialog offers Empty/Copy/Import instead
    await expect(page.getByTestId('new-workflow-source-template')).toHaveCount(0)
    await expect(page.getByTestId('new-workflow-source-empty')).toHaveAttribute('data-selected', 'true')
    await page.getByTestId('new-workflow-submit').click()
    await expect(page).toHaveURL(new RegExp(`/workflows/${name}$`))
    await expect(page.getByTestId('editor-canvas')).toBeVisible()

    const types = (await (await request.get('/api/workflow-types')).json()) as { id: string; icon: string; color: string }[]
    const t = types.find((x) => x.id === typeId)
    expect(t).toMatchObject({ icon: 'rocket', color: 'violet' })
    expect((await workflowDetail(request, name)).meta.type).toBe(typeId)
    // the workflows page gains a filter chip for it
    await page.goto(rp('/workflows'))
    await expect(page.getByTestId(`type-chip-${typeId}`)).toBeVisible()
    await deleteWorkflow(request, name)
    await request.delete(`/api/workflow-types/${typeId}`)
  })

  test('create from a template of the dev type', async ({ page, request }) => {
    const name = uniqueName('tpl').toLowerCase()
    await page.goto(rp('/workflows'))
    await page.getByTestId('new-workflow-button').click()
    await page.getByTestId('new-workflow-name').fill(name)
    await page.getByTestId('new-workflow-description').fill('From the dev template')
    await page.getByTestId('new-workflow-type').click()
    await page.getByTestId('type-option-dev').click()
    await expect(page.getByTestId('new-workflow-source-template')).toHaveAttribute('data-selected', 'true')
    await page.getByTestId('new-workflow-submit').click()
    await expect(page).toHaveURL(new RegExp(`/workflows/${name}$`))
    await expect(page.locator('[data-testid^="node-"]')).toHaveCount(await devTemplateNodes(request))
    await deleteWorkflow(request, name)
  })

  test('create from a copy of another workflow', async ({ page, request }) => {
    const src = await createWorkflow(request, 'template', 'cpsrc')
    const name = uniqueName('cp').toLowerCase()
    try {
      await page.goto(rp('/workflows'))
      await page.getByTestId('new-workflow-button').click()
      await page.getByTestId('new-workflow-name').fill(name)
      await page.getByTestId('new-workflow-description').fill('A copy')
      await page.getByTestId('new-workflow-source-copy').click()
      await page.getByTestId('new-workflow-copy').click()
      await page.getByRole('option', { name: new RegExp(src) }).click()
      await page.getByTestId('new-workflow-submit').click()
      await expect(page).toHaveURL(new RegExp(`/workflows/${name}$`))
      const a = await workflowDetail(request, name)
      const b = await workflowDetail(request, src)
      expect(a.latest_version).toBe(1)
      expect(a.latest!.nodes).toEqual(b.latest!.nodes)
    } finally {
      await deleteWorkflow(request, name)
      await deleteWorkflow(request, src)
    }
  })

  test('import from beta', async ({ page, request }) => {
    const src = await createWorkflow(request, 'template', 'bsrc', 'beta')
    const name = uniqueName('im').toLowerCase()
    try {
      await page.goto(rp('/workflows'))
      await page.getByTestId('new-workflow-button').click()
      await page.getByTestId('new-workflow-name').fill(name)
      await page.getByTestId('new-workflow-description').fill('Imported from beta')
      await page.getByTestId('new-workflow-source-import').click()
      await page.getByTestId('import-repo').click()
      await page.getByRole('option', { name: /beta/ }).click()
      await page.getByTestId('import-workflow').click()
      await page.getByRole('option', { name: new RegExp(src) }).click()
      await page.getByTestId('new-workflow-submit').click()
      await expect(page).toHaveURL(new RegExp(`/workflows/${name}$`))
      const a = await workflowDetail(request, name)
      const b = await workflowDetail(request, src, 'beta')
      expect(a.latest!.nodes.length).toBe(b.latest!.nodes.length)
      expect((await request.get(`${api('beta')}/workflows/${name}`)).status()).toBe(404)
    } finally {
      await deleteWorkflow(request, name)
      await deleteWorkflow(request, src, 'beta')
    }
  })
})

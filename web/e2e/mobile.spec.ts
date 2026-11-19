import { test, expect, type Locator } from '@playwright/test'
import { createFactory, openEditor, nodeCount, expectNodeCount, noHorizontalScroll, deleteFactory, api, rp } from './helpers'

/** Touch long-press (the node card listens for pointerType === 'touch'). */
async function longPress(el: Locator) {
  const box = (await el.boundingBox())!
  const init = { pointerType: 'touch', isPrimary: true, clientX: box.x + box.width / 2, clientY: box.y + 16, bubbles: true }
  await el.dispatchEvent('pointerdown', init)
  await el.page().waitForTimeout(650)
  await el.dispatchEvent('pointerup', init)
}

test.describe('editor (mobile)', () => {
  test.skip(({ isMobile }) => !isMobile, 'mobile only')

  test('no horizontal scroll on list and editor; touch-sized controls', async ({ page, request }) => {
    // a maximum-length name must not stretch the card grid past the screen
    const long = `long-${'x'.repeat(50)}-${Date.now().toString(36)}`.slice(0, 64)
    expect((await request.post(`${api()}/factories`, { data: { name: long, source: 'empty' } })).status()).toBe(201)
    await page.goto(rp('/factories'))
    await expect(page.getByTestId('new-factory-button')).toBeVisible()
    expect(await noHorizontalScroll(page)).toBe(true)
    const vw = page.viewportSize()!.width
    for (const card of await page.getByTestId('factory-card').all()) {
      const b = (await card.boundingBox())!
      expect(b.x + b.width).toBeLessThanOrEqual(vw)
      const menu = (await card.getByTestId('factory-card-menu').boundingBox())!
      expect(menu.x + menu.width).toBeLessThanOrEqual(vw)
    }
    await deleteFactory(request, long)
    const name = await createFactory(request, 'template')
    await openEditor(page, name)
    expect(await noHorizontalScroll(page)).toBe(true)
    await expect(page.getByTestId('palette')).toBeHidden()
    for (const id of ['add-node-fab', 'save-button', 'undo-button', 'validation-pill', 'overflow-menu', 'back-button']) {
      const b = (await page.getByTestId(id).boundingBox())!
      expect(b.height, id).toBeGreaterThanOrEqual(44)
      expect(b.width, id).toBeGreaterThanOrEqual(44)
    }
    await deleteFactory(request, name)
  })

  test('add node via FAB, edit in drawer, connect via sheet, save, persist', async ({ page, request }) => {
    const name = await createFactory(request, 'template')
    await openEditor(page, name)
    const before = await nodeCount(page)

    await page.getByTestId('add-node-fab').tap()
    await page.getByTestId('add-node-option-agent').tap()
    await expectNodeCount(page, before + 1)

    // The new node is selected and the inspector drawer opens.
    await expect(page.getByTestId('inspector')).toBeVisible()
    await page.getByTestId('inspector-name').fill('Mobile Agent')
    await page.getByTestId('inspector-agent-select').tap()
    await page.getByRole('option').first().tap()

    await page.getByTestId('connect-to-button').tap()
    await page.getByTestId('connect-outcome-done').tap()
    await page.locator('[data-testid^="connect-target-"]').first().tap()

    // Save stays reachable while the (non-modal) inspector drawer is open.
    await page.getByTestId('save-button').tap()
    await expect(page.getByTestId('save-status')).toHaveAttribute('data-status', 'saved')

    await page.reload()
    await expectNodeCount(page, before + 1)
    await expect(page.getByTestId('draft-banner')).toHaveCount(0)
    expect(await noHorizontalScroll(page)).toBe(true)
    const body = await (await request.get(`${api()}/factories/${name}`)).json()
    const agent = body.factory.nodes.find((n: { name: string }) => n.name === 'Mobile Agent')
    expect(agent?.agent).toBeTruthy()
    expect(body.factory.edges.some((e: { source: string }) => e.source === agent.id)).toBe(true)
    await deleteFactory(request, name)
  })

  test('long-press a node: action sheet, duplicate, delete, connect via "Connect to…"', async ({ page, request }) => {
    const name = await createFactory(request, 'template')
    await openEditor(page, name)
    const selectedId = async (type: string) =>
      (await page.locator(`[data-node-type="${type}"][data-selected="true"]`).getAttribute('data-testid'))!.replace('node-', '')
    const closeInspector = () => page.getByRole('button', { name: /close inspector/i }).tap()

    // An End node has no outcomes: "Connect to…" is disabled. Delete it from the sheet.
    await page.getByTestId('add-node-fab').tap()
    await page.getByTestId('add-node-option-end').tap()
    await expectNodeCount(page, 12)
    const endId = await selectedId('end')
    await closeInspector()
    await longPress(page.getByTestId(`node-${endId}`))
    const sheet = page.getByTestId('node-action-sheet')
    await expect(sheet).toBeVisible()
    await expect(sheet.getByTestId('connect-to-button')).toBeDisabled()
    await sheet.getByTestId('node-action-delete').tap()
    await expectNodeCount(page, 11)

    // New agent: duplicate from the sheet, then connect it to the template's End.
    await page.getByTestId('add-node-fab').tap()
    await page.getByTestId('add-node-option-agent').tap()
    await expectNodeCount(page, 12)
    const agentId = await selectedId('agent')
    await closeInspector()
    await longPress(page.getByTestId(`node-${agentId}`))
    await sheet.getByTestId('node-action-duplicate').tap()
    await expectNodeCount(page, 13)

    await longPress(page.getByTestId(`node-${agentId}`))
    await sheet.getByTestId('connect-to-button').tap()
    await expect(page.getByTestId('connect-sheet')).toBeVisible()
    await page.getByTestId('connect-outcome-done').tap()
    await page.getByTestId('connect-target-n_end').tap()
    await expect(page.getByTestId('connect-sheet')).toHaveCount(0)
    await expect(page.getByRole('group', { name: `Edge from ${agentId} to n_end` })).toHaveCount(1)
    await deleteFactory(request, name)
  })
})

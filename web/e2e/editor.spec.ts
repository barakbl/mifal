import { test, expect, type Page } from '@playwright/test'
import { createFactory, openEditor, nodes, nodeCount, expectNodeCount, deleteFactory, uniqueName, api } from './helpers'

/** Status is exposed as data-status; "Draft saved" / "Unsaved changes" must not count as saved. */
async function expectSaved(page: Page) {
  await expect(page.getByTestId('save-status')).toHaveAttribute('data-status', 'saved')
}

async function runCommand(page: Page, query: string) {
  await page.keyboard.press('ControlOrMeta+k')
  const input = page.getByTestId('command-input')
  await expect(input).toBeVisible()
  await input.fill(query)
  await page.keyboard.press('Enter')
  await expect(input).toHaveCount(0)
}

test.describe('editor (desktop)', () => {
  test.skip(({ isMobile }) => isMobile, 'desktop only')

  test('add agent node, edit, connect, save, persist', async ({ page, request }) => {
    const name = await createFactory(request, 'template')
    await openEditor(page, name)
    const before = await nodeCount(page)

    await page.getByTestId('palette-item-agent').click()
    await expectNodeCount(page, before + 1)

    // The newly added node is selected -> inspector shows it.
    await expect(page.getByTestId('inspector')).toBeVisible()
    await page.getByTestId('inspector-name').fill('E2E Agent')

    await page.getByTestId('inspector-agent-select').click()
    await page.getByRole('option').first().click()

    // Connect via the connect-to flow: done -> first other node.
    await page.getByTestId('connect-to-button').click()
    await page.getByTestId('connect-outcome-done').click()
    await page.locator('[data-testid^="connect-target-"]').first().click()

    await expect(page.getByTestId('save-status')).not.toHaveAttribute('data-status', 'saved')
    await page.getByTestId('save-button').click()
    await expectSaved(page)

    await page.reload()
    await expect(page.getByTestId('editor-canvas')).toBeVisible()
    await expectNodeCount(page, before + 1)
    await expect(page.getByTestId('draft-banner')).toHaveCount(0)

    const body = await (await request.get(`${api()}/factories/${name}`)).json()
    const agent = body.factory.nodes.find((n: { name: string }) => n.name === 'E2E Agent')
    expect(agent?.type).toBe('agent')
    expect(agent?.agent).toBeTruthy()
    expect(body.factory.edges.some((e: { source: string; outcome: string }) => e.source === agent.id && e.outcome === 'done')).toBe(true)
    expect(body.draft).toBeNull()
    await deleteFactory(request, name)
  })

  test('saving with errors asks for confirmation', async ({ page, request }) => {
    const name = await createFactory(request, 'template')
    await openEditor(page, name)
    await page.getByTestId('palette-item-check').click() // no check chosen, no outgoing edges -> errors
    await page.getByTestId('save-button').click()
    await expect(page.getByTestId('confirm-save-dialog')).toBeVisible()
    await page.getByTestId('save-anyway-button').click()
    await expectSaved(page)
    await deleteFactory(request, name)
  })

  test('undo and redo change the node count', async ({ page, request }) => {
    const name = await createFactory(request, 'template')
    await openEditor(page, name)
    const before = await nodeCount(page)
    await page.getByTestId('palette-item-agent').click()
    await expectNodeCount(page, before + 1)
    await page.getByTestId('undo-button').click()
    await expectNodeCount(page, before)
    await page.getByTestId('redo-button').click()
    await expectNodeCount(page, before + 1)
    // keyboard too
    await page.getByTestId('editor-canvas').click({ position: { x: 20, y: 20 } })
    await page.keyboard.press('ControlOrMeta+z')
    await expectNodeCount(page, before)
    await page.keyboard.press('ControlOrMeta+Shift+z')
    await expectNodeCount(page, before + 1)
    await deleteFactory(request, name)
  })

  test('validation pill reports errors; clicking an issue focuses the node', async ({ page, request }) => {
    const name = await createFactory(request, 'template')
    await openEditor(page, name)
    await expect(page.getByTestId('validation-pill')).toHaveAttribute('data-errors', '0')
    await page.getByTestId('palette-item-check').click()
    await expect(page.getByTestId('validation-pill')).not.toHaveAttribute('data-errors', '0')
    await expect(page.getByTestId('validation-pill')).toContainText(/error/i)

    // Deselect, then reach the node through the panel.
    await page.keyboard.press('Escape')
    const check = page.getByTestId('editor-canvas').locator('[data-node-type="check"]').last()
    await expect(check).not.toHaveAttribute('data-selected', 'true')
    await page.getByTestId('validation-pill').click()
    const panel = page.getByTestId('validation-panel')
    await expect(panel).toBeVisible()
    await panel.getByTestId('validation-issue').filter({ hasText: /check/i }).first().click()
    await expect(check).toHaveAttribute('data-selected', 'true')
    await expect(page.getByTestId('inspector-check-select')).toBeVisible()
    await expect(check).toBeInViewport()
    await deleteFactory(request, name)
  })

  test('draft banner: restore and discard', async ({ page, request }) => {
    const name = await createFactory(request, 'template')
    await openEditor(page, name)
    const before = await nodeCount(page)
    await page.getByTestId('palette-item-agent').click()
    await expectNodeCount(page, before + 1)
    // Wait for the 800ms debounced autosave to hit the server.
    await expect
      .poll(async () => ((await (await request.get(`${api()}/factories/${name}`)).json()).draft ? 1 : 0), { timeout: 10_000 })
      .toBe(1)
    await expect(page.getByTestId('save-status')).toHaveAttribute('data-status', 'draft')

    // Restore
    await page.reload()
    await expect(page.getByTestId('draft-banner')).toBeVisible()
    await expectNodeCount(page, before)
    await page.getByTestId('draft-restore').click()
    await expectNodeCount(page, before + 1)

    // Discard: reload again, draft still exists since nothing was saved.
    await page.reload()
    await expect(page.getByTestId('draft-banner')).toBeVisible()
    await page.getByTestId('draft-discard').click()
    await expect(page.getByTestId('draft-banner')).toHaveCount(0)
    await expectNodeCount(page, before)
    await expect.poll(async () => (await (await request.get(`${api()}/factories/${name}`)).json()).draft).toBeNull()
    await deleteFactory(request, name)
  })

  test('nodes exist on the seeded template', async ({ page, request }) => {
    const name = await createFactory(request, 'template')
    await openEditor(page, name)
    await expect(nodes(page).first()).toBeVisible()
    await expect(page.getByTestId('editor-canvas').locator('[data-node-type="start"]')).toHaveCount(1)
    await expectNodeCount(page, 11)
    await deleteFactory(request, name)
  })

  test('save as creates a copy with unsaved changes and opens it', async ({ page, request }) => {
    const name = await createFactory(request, 'template')
    const copy = uniqueName('saveas')
    await openEditor(page, name)
    const before = await nodeCount(page)
    await page.getByTestId('palette-item-end').click()
    await expectNodeCount(page, before + 1)

    await page.getByTestId('save-as-button').click()
    await page.getByTestId('save-as-name').fill(name) // taken
    await page.getByTestId('save-as-submit').click()
    await expect(page.getByTestId('save-as-dialog').getByRole('alert')).toContainText(/already exists/i)
    await page.getByTestId('save-as-name').fill(copy)
    await page.getByTestId('save-as-submit').click()

    await expect(page).toHaveURL(new RegExp(`/f/${copy}$`))
    await expectNodeCount(page, before + 1)
    await expectSaved(page)
    const saved = await (await request.get(`${api()}/factories/${copy}`)).json()
    expect(saved.factory.name).toBe(copy)
    expect(saved.factory.nodes).toHaveLength(before + 1)
    // The original is untouched.
    const orig = await (await request.get(`${api()}/factories/${name}`)).json()
    expect(orig.factory.nodes).toHaveLength(before)
    await deleteFactory(request, name)
    await deleteFactory(request, copy)
  })

  test('copy and paste nodes (also across factories), with fresh ids', async ({ page, request, context }) => {
    await context.grantPermissions(['clipboard-read', 'clipboard-write'])
    const a = await createFactory(request, 'template')
    const b = await createFactory(request, 'empty')
    await openEditor(page, a)
    const before = await nodeCount(page)
    const agents = page.getByTestId('editor-canvas').locator('[data-node-type="agent"]')
    const agentsBefore = await agents.count()
    const planner = page.getByTestId('node-n_plan')
    await planner.click()
    await expect(planner).toHaveAttribute('data-selected', 'true')
    await page.keyboard.press('ControlOrMeta+c')
    await page.keyboard.press('ControlOrMeta+v')
    await expectNodeCount(page, before + 1)
    await expect(agents).toHaveCount(agentsBefore + 1)
    // the pasted copy (new id) is the selection, and it is offset rather than stacked on the original
    const sel = page.locator('[data-selected="true"][data-node-type="agent"]')
    await expect(sel).toHaveCount(1)
    await expect(sel).not.toHaveAttribute('data-testid', 'node-n_plan')
    const [b1, b2] = [await planner.boundingBox(), await sel.boundingBox()]
    expect(b1 && b2 && (b1.x !== b2.x || b1.y !== b2.y)).toBe(true)

    // Paste into a different factory.
    await openEditor(page, b)
    await expectNodeCount(page, 0)
    await page.getByTestId('editor-canvas').click({ position: { x: 40, y: 40 } })
    await page.keyboard.press('ControlOrMeta+v')
    await expectNodeCount(page, 1)
    await expect(page.getByTestId('node-n_plan')).toHaveCount(0)
    await expect(page.getByTestId('editor-canvas')).toContainText('Planner')
    await deleteFactory(request, a)
    await deleteFactory(request, b)
  })

  test('auto-layout arranges nodes left to right and keeps them in view', async ({ page, request }) => {
    const name = uniqueName('layout')
    const tpl = await (await request.get(`${api()}/factories/default`)).json()
    // Scramble positions: stack everything on one spot.
    const factory = { ...tpl.factory, name, nodes: tpl.factory.nodes.map((n: object, i: number) => ({ ...n, position: { x: (i % 2) * 40, y: i * 30 } })) }
    expect((await request.post(`${api()}/factories`, { data: { name, source: 'content', factory } })).status()).toBe(201)
    await openEditor(page, name)

    await page.getByTestId('autolayout-button').click()
    await expect(page.getByTestId('save-status')).not.toHaveAttribute('data-status', 'saved')
    // Wait for the animation, then save and inspect the stored positions.
    await expect(async () => {
      await page.getByTestId('save-button').click()
      await expectSaved(page)
    }).toPass()
    const saved = (await (await request.get(`${api()}/factories/${name}`)).json()).factory
    const x = (id: string) => saved.nodes.find((n: { id: string }) => n.id === id).position.x
    const chain = ['n_start', 'n_plan', 'n_code', 'n_tests', 'n_lint', 'n_rev_code', 'n_join', 'n_end']
    for (let i = 1; i < chain.length; i++) expect(x(chain[i])).toBeGreaterThan(x(chain[i - 1]))
    // the four parallel reviewers share one layer (column)
    const reviewers = ['n_rev_code', 'n_rev_ui', 'n_rev_ux', 'n_rev_sec']
    expect(new Set(reviewers.map(x)).size).toBe(1)
    // fit view ran: every node is inside the canvas
    for (const id of [...chain, ...reviewers]) await expect(page.getByTestId(`node-${id}`)).toBeInViewport()
    // undoable as one step
    await page.getByTestId('undo-button').click()
    await expect(page.getByTestId('save-status')).not.toHaveAttribute('data-status', 'saved')
    await deleteFactory(request, name)
  })

  test('command palette runs editor commands', async ({ page, request }) => {
    const name = await createFactory(request, 'template')
    await openEditor(page, name)
    const before = await nodeCount(page)
    await runCommand(page, 'Add Agent node')
    await expectNodeCount(page, before + 1)
    await runCommand(page, 'Keyboard shortcuts')
    await expect(page.getByTestId('shortcuts-dialog')).toBeVisible()
    await page.keyboard.press('Escape')
    await expect(page.getByTestId('shortcuts-dialog')).toHaveCount(0)
    // "?" opens the shortcut sheet directly
    await page.getByTestId('editor-canvas').click({ position: { x: 20, y: 20 } })
    await page.keyboard.press('?')
    await expect(page.getByTestId('shortcuts-dialog')).toBeVisible()
    await deleteFactory(request, name)
  })

  test('unsaved changes guard programmatic navigation (command palette)', async ({ page, request }) => {
    const name = await createFactory(request, 'template')
    await openEditor(page, name)
    await page.getByTestId('palette-item-agent').click()

    await runCommand(page, 'Go to factories')
    await expect(page.getByTestId('leave-dialog')).toBeVisible()
    await page.getByTestId('leave-stay').click()
    await expect(page).toHaveURL(new RegExp(`/f/${name}$`))

    await page.getByTestId('back-button').click()
    await expect(page.getByTestId('leave-dialog')).toBeVisible()
    await page.getByTestId('leave-confirm').click()
    await expect(page).toHaveURL(/\/factories$/)
    await expect(page.getByTestId('new-factory-button')).toBeVisible()
    await deleteFactory(request, name)
  })
})

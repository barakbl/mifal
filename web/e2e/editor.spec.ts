import { test, expect, type Page } from '@playwright/test'
import { createWorkflow, openEditor, nodes, nodeCount, expectNodeCount, deleteWorkflow, uniqueName, api, workflowDetail, devTemplateNodes } from './helpers'

/** Status is exposed as data-status: "saved" = no changes since the latest version; "draft" = autosaved draft. */
async function expectSaved(page: Page) {
  await expect(page.getByTestId('save-status')).toHaveAttribute('data-status', 'saved')
}

/** Publish from the top bar (inactive test workflows: "Activate now" is unticked by default). */
async function publish(page: Page, note = '') {
  await page.getByTestId('publish-button').click()
  await expect(page.getByTestId('publish-dialog')).toBeVisible()
  if (note) await page.getByTestId('publish-note').fill(note)
  await page.getByTestId('publish-submit').click()
  await expect(page.getByTestId('publish-dialog')).toHaveCount(0)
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

  test('the top bar links to the workflow board', async ({ page, request }) => {
    const id = await createWorkflow(request, 'template')
    await openEditor(page, id)
    await expect(page.getByTestId('board-link')).toBeVisible()
    await page.getByTestId('board-link').click()
    await expect(page).toHaveURL(new RegExp(`/w/${id}$`))
    await deleteWorkflow(request, id)
  })

  test('add agent node, edit, connect: autosaves a draft, then publishes v2', async ({ page, request }) => {
    const id = await createWorkflow(request, 'template')
    await openEditor(page, id)
    const before = await nodeCount(page)
    await expectSaved(page)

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
    // the draft autosaves (debounced) without any button
    await expect.poll(async () => (await workflowDetail(request, id)).has_draft, { timeout: 10_000 }).toBe(true)
    await expect(page.getByTestId('save-status')).toHaveAttribute('data-status', 'draft')

    // a reload comes back on the draft
    await page.reload()
    await expect(page.getByTestId('editor-canvas')).toBeVisible()
    await expectNodeCount(page, before + 1)
    await expect(page.getByTestId('version-menu')).toContainText(/draft/i)

    await publish(page, 'Added an agent')
    await expectSaved(page)
    await expect(page.getByTestId('version-menu')).toContainText('v2')
    const d = await workflowDetail(request, id)
    expect(d.latest_version).toBe(2)
    expect(d.has_draft).toBe(false)
    expect(d.meta.active_version).toBeNull()
    const body = await (await request.get(`${api()}/workflows/${id}/versions/2`)).json()
    expect(body.note).toBe('Added an agent')
    const agent = body.graph.nodes.find((n: { name: string }) => n.name === 'E2E Agent')
    expect(agent?.type).toBe('agent')
    expect(agent?.agent).toBeTruthy()
    expect(body.graph.edges.some((e: { source: string; outcome: string }) => e.source === agent.id && e.outcome === 'done')).toBe(true)
    await deleteWorkflow(request, id)
  })

  test('publishing with errors warns, and can be published without activating', async ({ page, request }) => {
    const id = await createWorkflow(request, 'template')
    await openEditor(page, id)
    await page.getByTestId('palette-item-check').click() // no check chosen, no outgoing edges -> errors
    await page.getByTestId('publish-button').click()
    await expect(page.getByTestId('publish-problems')).toBeVisible()
    await page.getByTestId('publish-submit').click()
    await expect(page.getByTestId('publish-dialog')).toHaveCount(0)
    await expectSaved(page)
    expect((await workflowDetail(request, id)).latest_version).toBe(2)
    await deleteWorkflow(request, id)
  })

  test('undo and redo change the node count', async ({ page, request }) => {
    const name = await createWorkflow(request, 'template')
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
    await deleteWorkflow(request, name)
  })

  test('validation pill reports errors; clicking an issue focuses the node', async ({ page, request }) => {
    const name = await createWorkflow(request, 'template')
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
    await deleteWorkflow(request, name)
  })

  test('the draft survives a reload and can be discarded', async ({ page, request }) => {
    const id = await createWorkflow(request, 'template')
    await openEditor(page, id)
    const before = await nodeCount(page)
    await page.getByTestId('palette-item-agent').click()
    await expectNodeCount(page, before + 1)
    // Wait for the debounced autosave to hit the server.
    await expect.poll(async () => (await workflowDetail(request, id)).has_draft, { timeout: 10_000 }).toBe(true)
    await expect(page.getByTestId('save-status')).toHaveAttribute('data-status', 'draft')

    await page.reload()
    await expectNodeCount(page, before + 1)

    // Discard goes through a confirm dialog and brings back the latest version.
    await page.getByTestId('overflow-menu').click()
    await page.getByTestId('discard-menu').click()
    await expect(page.getByTestId('discard-dialog')).toBeVisible()
    await page.getByTestId('discard-confirm').click()
    await expectNodeCount(page, before)
    await expectSaved(page)
    await expect.poll(async () => (await workflowDetail(request, id)).has_draft).toBe(false)
    await deleteWorkflow(request, id)
  })

  test('nodes exist on the seeded template', async ({ page, request }) => {
    const name = await createWorkflow(request, 'template')
    await openEditor(page, name)
    await expect(nodes(page).first()).toBeVisible()
    await expect(page.getByTestId('editor-canvas').locator('[data-node-type="start"]')).toHaveCount(1)
    await expectNodeCount(page, await devTemplateNodes(request))
    await deleteWorkflow(request, name)
  })

  test('copy and paste nodes (also across workflows), with fresh ids', async ({ page, request, context }) => {
    await context.grantPermissions(['clipboard-read', 'clipboard-write'])
    const a = await createWorkflow(request, 'template')
    const b = await createWorkflow(request, 'empty')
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

    // Paste into a different workflow.
    await openEditor(page, b)
    await expectNodeCount(page, 2) // an empty workflow's draft is Start -> End
    await page.getByTestId('editor-canvas').click({ position: { x: 40, y: 400 } })
    await page.keyboard.press('ControlOrMeta+v')
    await expectNodeCount(page, 3)
    await expect(page.getByTestId('node-n_plan')).toHaveCount(0)
    await expect(page.getByTestId('editor-canvas')).toContainText('Planner')
    await deleteWorkflow(request, a)
    await deleteWorkflow(request, b)
  })

  test('auto-layout arranges nodes left to right and keeps them in view', async ({ page, request }) => {
    const id = uniqueName('layout').toLowerCase()
    const tpl = await workflowDetail(request, 'default')
    // Scramble positions: stack everything on one spot.
    const graph = { ...tpl.latest!, nodes: tpl.latest!.nodes.map((n, i) => ({ ...n, position: { x: (i % 2) * 40, y: i * 30 } })) }
    const res = await request.post(`${api()}/workflows`, { data: { id, name: id, description: 'layout test', type: 'dev', source: 'content', graph } })
    expect(res.status(), await res.text()).toBe(201)
    await openEditor(page, id)

    await page.getByTestId('autolayout-button').click()
    await expect(page.getByTestId('save-status')).not.toHaveAttribute('data-status', 'saved')
    // Wait for the animation, then publish and inspect the stored positions.
    await expect(async () => {
      await page.getByTestId('publish-button').click()
      await expect(page.getByTestId('publish-dialog')).toBeVisible({ timeout: 2_000 })
    }).toPass()
    await page.getByTestId('publish-submit').click()
    await expect(page.getByTestId('publish-dialog')).toHaveCount(0)
    await expectSaved(page)
    const saved = (await (await request.get(`${api()}/workflows/${id}/versions/2`)).json()).graph
    const x = (nid: string) => saved.nodes.find((n: { id: string }) => n.id === nid).position.x
    const chain = ['n_start', 'n_plan', 'n_code', 'n_lint', 'n_tests', 'n_rev_code', 'n_join', 'n_end']
    for (let i = 1; i < chain.length; i++) expect(x(chain[i])).toBeGreaterThan(x(chain[i - 1]))
    // the seven parallel reviewers share one layer (column)
    const reviewers = ['n_rev_code', 'n_rev_ui', 'n_rev_ux', 'n_rev_sec', 'n_rev_docs', 'n_rev_mig', 'n_rev_spec']
    expect(new Set(reviewers.map(x)).size).toBe(1)
    // fit view ran: every node is inside the canvas
    for (const nid of [...chain, ...reviewers]) await expect(page.getByTestId(`node-${nid}`)).toBeInViewport()
    // undoable as one step
    await page.getByTestId('undo-button').click()
    await expect(page.getByTestId('save-status')).not.toHaveAttribute('data-status', 'saved')
    await deleteWorkflow(request, id)
  })

  test('command palette runs editor commands', async ({ page, request }) => {
    const name = await createWorkflow(request, 'template')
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
    await deleteWorkflow(request, name)
  })

  // Autosave makes leaving safe; the guard only applies while the draft could not be saved (simulated by failing the PUT).
  test('leave guard while the draft cannot be saved (command palette and back button)', async ({ page, request }) => {
    const id = await createWorkflow(request, 'template')
    await openEditor(page, id)
    await page.route(`**/api/repos/alpha/workflows/${id}/draft`, (route) => route.fulfill({ status: 500, json: { detail: 'disk full' } }))
    await page.getByTestId('palette-item-agent').click()
    await expect(page.getByTestId('save-status')).toHaveAttribute('data-status', 'error', { timeout: 15_000 })

    await runCommand(page, 'Go to Workflows')
    await expect(page.getByTestId('leave-dialog')).toBeVisible()
    await page.getByTestId('leave-stay').click()
    await expect(page).toHaveURL(new RegExp(`/workflows/${id}$`))

    await page.getByTestId('back-button').click()
    await expect(page.getByTestId('leave-dialog')).toBeVisible()
    await page.getByTestId('leave-confirm').click()
    await expect(page).toHaveURL(/\/workflows$/)
    await expect(page.getByTestId('new-workflow-button')).toBeVisible()
    await page.unrouteAll({ behavior: 'ignoreErrors' })
    await deleteWorkflow(request, id)
  })
})

import { test, expect } from '@playwright/test'
import { api, createWorkflow, deleteWorkflow, card, ensureInBacklog, wp } from './helpers'

// Alpha issue #13 is owned by this spec. Moving it to Ready in alpha must never show in beta.
test.describe('repo isolation', () => {
  test.skip(({ isMobile }) => isMobile, 'desktop')

  test('an issue moved to Ready in alpha does not appear in beta, and beta keeps its own issues', async ({ page, request }) => {
    // an unclaimed ticket has no board (#522): claim alpha #13 and beta #2 (no other spec uses beta #2)
    await ensureInBacklog(request, 13, 'alpha')
    await ensureInBacklog(request, 2, 'beta')
    await page.goto(wp('default', 'alpha'))
    await expect(card(page, 13)).toHaveAttribute('data-column', 'backlog')
    await expect(card(page, 13)).toContainText('Add retry to the sync job')

    const res = await request.post(`${api('alpha')}/issues/13/move`, { data: { to: 'ready', workflow: 'default' } })
    expect(res.status(), await res.text()).toBe(200)
    await expect(card(page, 13)).not.toHaveAttribute('data-column', 'backlog')

    // beta: its own issue set, none of them moved, and no #13. Only the claimed ones are on its board (#2 here).
    const board = await (await request.get(`${api('beta')}/workflows/default/board`)).json() as { cards: { number: number; column: string; title: string }[] }
    const numbers = board.cards.map((c) => c.number)
    expect(numbers).toContain(2)
    expect(numbers.every((n) => n >= 1 && n <= 8)).toBe(true)
    expect(board.cards.find((c) => c.number === 13)).toBeUndefined()
    expect(board.cards.find((c) => c.number === 2)!.title).toBe('Add gadget tagging')

    await page.goto(wp('default', 'beta'))
    await expect(page.getByTestId('column-backlog')).toBeVisible()
    await expect(card(page, 2)).toBeVisible()
    await expect(card(page, 13)).toHaveCount(0)
    await expect(page.getByText('Add retry to the sync job')).toHaveCount(0)

    // and the per-repo runs list is separate too
    const betaRuns = (await (await request.get(`${api('beta')}/runs?ticket=13`)).json()) as unknown[]
    expect(betaRuns).toHaveLength(0)
  })

  test('each repo has its own workflows and fake GitHub state', async ({ request }) => {
    const a = await (await request.get('/api/repos/alpha')).json()
    const b = await (await request.get('/api/repos/beta')).json()
    expect(a.github).toBe('acme/widgets')
    expect(b.github).toBe('globex/gadgets')
    expect(a.path).not.toBe(b.path)
    const id = await createWorkflow(request, 'empty', 'iso')
    try {
      expect((await request.get(`${api('alpha')}/workflows/${id}`)).status()).toBe(200)
      expect((await request.get(`${api('beta')}/workflows/${id}`)).status()).toBe(404)
      // alpha has a second active workflow, beta only its default
      const beta = (await (await request.get(`${api('beta')}/workflows`)).json()) as { meta: { id: string } }[]
      expect(beta.map((w) => w.meta.id)).not.toContain('security')
    } finally {
      await deleteWorkflow(request, id)
    }
  })
})

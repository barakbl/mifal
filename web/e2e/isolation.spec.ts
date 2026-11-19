import { test, expect } from '@playwright/test'
import { api, card, rp, setActiveFactory } from './helpers'

// Alpha issue #13 is owned by this spec. Moving it to Ready in alpha must never show in beta.
test.describe('repo isolation', () => {
  test.skip(({ isMobile }) => isMobile, 'desktop')

  test.beforeAll(async ({ request }) => {
    await setActiveFactory(request, 'default', 'alpha')
  })

  test('an issue moved to Ready in alpha does not appear in beta, and beta keeps its own issues', async ({ page, request }) => {
    await page.goto(rp('', 'alpha'))
    await expect(card(page, 13)).toHaveAttribute('data-column', 'backlog')
    await expect(card(page, 13)).toContainText('Add retry to the sync job')

    const res = await request.post(`${api('alpha')}/issues/13/move`, { data: { to: 'ready' } })
    expect(res.status(), await res.text()).toBe(200)
    await expect(card(page, 13)).not.toHaveAttribute('data-column', 'backlog')

    // beta: its own issue set (1-8), none of them moved, and no #13
    const board = await (await request.get(`${api('beta')}/board`)).json() as { cards: { number: number; column: string; title: string }[] }
    expect(board.cards.map((c) => c.number).sort((a, b) => a - b)).toEqual([1, 2, 3, 4, 5, 6, 7, 8])
    expect(board.cards.find((c) => c.number === 13)).toBeUndefined()
    expect(board.cards.find((c) => c.number === 1)!.title).toBe('Gadget list is empty after login')

    await page.goto(rp('', 'beta'))
    await expect(page.getByTestId('column-backlog')).toBeVisible()
    await expect(card(page, 1)).toBeVisible()
    await expect(card(page, 13)).toHaveCount(0)
    await expect(page.getByText('Add retry to the sync job')).toHaveCount(0)

    // and the per-repo runs list is separate too
    const betaRuns = (await (await request.get(`${api('beta')}/runs?ticket=13`)).json()) as unknown[]
    expect(betaRuns).toHaveLength(0)
  })

  test('each repo has its own factories and fake GitHub state', async ({ request }) => {
    const a = await (await request.get('/api/repos/alpha')).json()
    const b = await (await request.get('/api/repos/beta')).json()
    expect(a.github).toBe('acme/widgets')
    expect(b.github).toBe('globex/gadgets')
    expect(a.path).not.toBe(b.path)
    const name = `iso-${Date.now().toString(36)}`
    expect((await request.post(`${api('alpha')}/factories`, { data: { name, source: 'empty' } })).status()).toBe(201)
    try {
      expect((await request.get(`${api('alpha')}/factories/${name}`)).status()).toBe(200)
      expect((await request.get(`${api('beta')}/factories/${name}`)).status()).toBe(404)
    } finally {
      await request.delete(`${api('alpha')}/factories/${name}`)
    }
  })
})

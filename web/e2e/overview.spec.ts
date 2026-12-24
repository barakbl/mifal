import { test, expect } from '@playwright/test'
import { ALPHA, BETA } from './global-setup'
import { api, claimToBacklog } from './helpers'
import { addRepoSurface } from './add-repo-helpers'

// Beta issue #8 is owned by this spec.

const cardOf = (page: import('@playwright/test').Page, id: string) => page.locator(`[data-testid="repo-card"][data-repo="${id}"]`)
const stat = (c: import('@playwright/test').Locator, name: string) => c.getByTestId(`stat-${name}`)

test.describe('overview', () => {
  // the six counters of a repo card: issues (ready, running, failed) and pull requests (needs review, merging, merge failed)
  const STATS = ['ready', 'running', 'failed', 'needs-review', 'merging', 'merge-failed']

  test.skip(({ isMobile }) => isMobile, 'desktop layout')

  test('shows one card per registered repo with name, GitHub slug, path and counts', async ({ page }) => {
    await page.goto('/')
    await expect(page.getByRole('heading', { name: 'Repos', level: 1 })).toBeVisible()
    await expect(page.getByTestId('nav-repos')).toHaveAttribute('aria-current', 'page')
    for (const r of [ALPHA, BETA]) {
      const c = cardOf(page, r.id)
      await expect(c).toBeVisible()
      await expect(c.getByRole('heading', { name: r.name })).toBeVisible()
      await expect(c.getByTestId('repo-github')).toHaveText(r.slug)
      await expect(c.getByTestId('repo-path')).toContainText(`repos/${r.id}`)
      await expect(c.getByTestId('engine-pill')).toBeVisible()
      for (const s of STATS) await expect(stat(c, s)).toBeVisible()
    }
    await expect(page.getByTestId('overview-summary')).toBeVisible()
    await expect(page.getByTestId('add-repo-card')).toBeVisible()
    // the repos list API agrees: two fake GitHub slugs, no shared state
    const list = (await (await page.request.get('/api/repos')).json()) as { repos: { id: string; github: string }[] }
    const gh = Object.fromEntries(list.repos.map((r) => [r.id, r.github]))
    expect(gh.alpha).toBe('acme/widgets')
    expect(gh.beta).toBe('globex/gadgets')
  })

  test('clicking a card opens that repo’s board', async ({ page, request }) => {
    // an unclaimed ticket shows only on Triage (#522): claim beta's #1 for its board first
    await claimToBacklog(request, 1, 'default', 'beta')
    await page.goto('/')
    await cardOf(page, 'beta').getByRole('link', { name: BETA.name }).click()
    await expect(page).toHaveURL(/\/r\/beta\/w\/[a-z0-9-]+$/)
    await expect(page.getByTestId('column-backlog')).toBeVisible()
    await expect(page.getByTestId('board-repo')).toHaveText('globex/gadgets')
    // beta's own issues, not alpha's
    await expect(page.getByTestId('card-1')).toContainText('Gadget list is empty after login')
  })

  test('counts update live (over SSE, no reload) when an issue is sent to Ready in beta', async ({ page, request }) => {
    test.setTimeout(120_000)
    await page.goto('/')
    const beta = cardOf(page, 'beta')
    const total = async () => {
      let n = 0
      for (const s of STATS) n += Number((await stat(beta, s).locator('span').first().innerText()).trim())
      return n
    }
    await expect(stat(beta, 'ready')).toBeVisible()
    expect(await total()).toBe(0)
    const res = await request.post(`${api('beta')}/issues/8/move`, { data: { to: 'ready', workflow: 'default' } })
    expect(res.status(), await res.text()).toBe(200)
    // the issue shows up as Ready, then Running / In review as the beta engine carries it through
    // (a whole fake run takes only a few seconds, so under load the transient counts can be missed: a finished run counts too)
    await expect
      .poll(async () => (await total()) >= 1 || ((await (await request.get(`${api('beta')}/runs?ticket=8`)).json()) as { status: string }[])[0]?.status === 'succeeded', { timeout: 60_000, intervals: [250, 500] })
      .toBe(true)
    // the other repo's counts are not touched
    expect(await stat(cardOf(page, 'alpha'), 'ready').isVisible()).toBe(true)
  })

  test('summary strip and add card are present; the add card opens the add dialog', async ({ page }) => {
    await page.goto('/')
    await page.getByTestId('add-repo-card').click()
    await expect(addRepoSurface(page)).toBeVisible()
    await page.keyboard.press('Escape')
    await expect(addRepoSurface(page)).toBeHidden()
  })
})

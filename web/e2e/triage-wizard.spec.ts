// #528: the triage list opens the wizard: list → Triage all → Board → Customise → Priority → Labels → Save & next → … → back on the list.
// The triage API is stubbed with fake data (a stateful two-ticket queue) so no other spec's issues are touched.
import { expect, test, type Page } from '@playwright/test'

const sug = (board: string) => ({ board, reason: 'Looks like it.', confidence: 0.9, runner_ups: [] })

async function stubTriage(page: Page, noSuggestion = false) {
  const tickets = [1, 2].map((n) => ({
    repo: 'alpha', number: n, title: `Fake ticket ${n}`, url: `https://github.com/acme/widgets/issues/${n}`, author: 'ann', labels: ['bug'],
    arrived_at: new Date(Date.now() - n * 3_600_000).toISOString(), suggestion: noSuggestion ? null : sug('dev'),
  }))
  const saved: number[] = []
  const list = () => {
    const items = tickets.filter((t) => !saved.includes(t.number))
    return { untriaged_count: items.length, items, recent: [] }
  }
  await page.route(/\/api\/(triage(\?.*)?|repos\/alpha\/triage(\/\d+)?)$/, async (route) => {
    const req = route.request()
    if (req.method() === 'POST') {
      const n = Number(new URL(req.url()).pathname.split('/').pop())
      saved.push(n)
      return route.fulfill({ json: { number: n, state: 'triaged' } })
    }
    return route.fulfill({ json: list() })
  })
  return saved
}

test('list → Triage all → wizard steps → Save & next … → back on the list with the empty state', async ({ page }) => {
  const saved = await stubTriage(page)
  await page.goto('/triage')
  await expect(page.getByTestId('triage-row')).toHaveCount(2)
  await expect(page.getByTestId('start-triage')).toHaveText(/Triage all 2 one by one/)
  await page.getByTestId('start-triage').click()
  for (const n of [1, 2]) {
    await expect(page).toHaveURL(new RegExp(`/r/alpha/triage/${n}$`))
    await expect(page.getByRole('heading', { name: `Fake ticket ${n}` })).toBeVisible()
    await page.getByRole('button', { name: 'Customise' }).click()
    await expect(page.getByTestId('triage-priority-option').first()).toBeVisible()
    await page.getByTestId('triage-primary').click() // Priority → Labels
    await expect(page.getByTestId('triage-label-chip').first()).toBeVisible()
    await page.getByTestId('triage-primary').click() // Save & next
    await expect.poll(() => saved.length).toBe(n)
  }
  await expect(page).toHaveURL(/\/triage\?repo=alpha$/)
  await expect(page.getByTestId('triage-empty')).toBeVisible()
})

test('Esc returns to the list', async ({ page }) => {
  await stubTriage(page)
  await page.goto('/triage')
  await page.getByTestId('triage-title').first().click()
  await expect(page).toHaveURL(/\/r\/alpha\/triage\/1$/)
  await expect(page.getByRole('heading', { name: 'Fake ticket 1' })).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(page).toHaveURL(/\/triage\?repo=alpha$/)
  await expect(page.getByTestId('triage-row')).toHaveCount(2)
})

test('the "No suggestion" chip opens its popover and does not open the wizard', async ({ page }) => {
  await stubTriage(page, true)
  await page.goto('/triage')
  await page.getByTestId('no-suggestion-chip').first().click()
  await expect(page.getByText('No suggestion', { exact: true }).last()).toBeVisible()
  await expect(page).toHaveURL(/\/triage(\?.*)?$/)
})

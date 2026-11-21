// Run view e2e (issues 7-9 are reserved for this spec). Needs the fake GitHub + fake agent backend
// (MIFAL_FAKE=1) with the active `default` workflow; steps appear live as the fake engine walks the graph.
import { expect, test, type APIRequestContext } from '@playwright/test'
import { api, rp, wp } from './helpers'

async function ready(request: APIRequestContext, n: number) {
  const res = await request.post(`${api()}/issues/${n}/move`, { data: { to: 'ready', workflow: 'default' } })
  expect(res.status(), await res.text()).toBeLessThan(300)
}

async function waitForRun(request: APIRequestContext, n: number) {
  await expect
    .poll(async () => (await request.get(`${api()}/runs?ticket=${n}`)).json().then((r: unknown[]) => r.length), { timeout: 60_000 })
    .toBeGreaterThan(0)
}

test.describe('run view', () => {
  test('click a card, watch steps appear live in the sheet, open the full page', async ({ page, request }) => {
    await ready(request, 7)
    await waitForRun(request, 7)

    await page.goto(wp())
    const card = page.getByTestId('card-7')
    await expect(card).toBeVisible({ timeout: 30_000 })
    await card.click()

    const sheet = page.getByTestId('run-sheet')
    await expect(sheet).toBeVisible()
    await expect(page).toHaveURL(/run=7\/1/)
    await expect(sheet.getByTestId('run-header')).toBeVisible()
    // steps appear while the run progresses
    await expect(sheet.getByTestId('step-row').first()).toBeVisible({ timeout: 30_000 })
    await expect.poll(() => sheet.getByTestId('step-row').count(), { timeout: 60_000 }).toBeGreaterThan(2)

    // a trace entry on an agent step
    const agentRow = sheet.locator('[data-testid="step-row"][data-step$="-planner"]').first()
    await agentRow.getByTestId('step-toggle').click()
    await agentRow.getByTestId('tab-trace').click()
    await expect(agentRow.getByTestId('trace-view')).toBeVisible()

    // Esc closes the sheet, deep link reopens it
    await page.keyboard.press('Escape')
    await expect(sheet).toBeHidden()
    await page.goto(wp() + '?run=7/1')
    await expect(page.getByTestId('run-sheet')).toBeVisible()

    await page.getByTestId('open-full-page').click()
    await expect(page).toHaveURL(/\/runs\/7\/1/)
    await expect(page.getByTestId('run-view')).toBeVisible()
    await expect(page.getByTestId('run-workflow')).toContainText(/Development.*v1|default.*v1/i)
    await expect(page.getByRole('navigation', { name: /breadcrumb/i }).getByText('Board')).toBeVisible()
  })

  test('diff and verdict tabs on a finished run', async ({ page, request }) => {
    await ready(request, 8)
    await waitForRun(request, 8)
    await page.goto(rp('/runs/8/1'))
    const view = page.getByTestId('run-view')
    await expect(view).toBeVisible()
    await expect(view).toHaveAttribute('data-run-status', /succeeded|failed/, { timeout: 90_000 })

    // match on the step id: other rows mention these names in their outcome chips ("pass → Code review +3")
    const coder = view.locator('[data-testid="step-row"][data-step$="-coder"]').first()
    await coder.getByTestId('step-toggle').click()
    await coder.getByTestId('tab-diff').click()
    await expect(page.getByTestId('diff-view')).toBeVisible()
    await expect(page.getByTestId('diff-file').first()).toBeVisible()

    const reviewer = view.locator('[data-testid="step-row"][data-step$="-code-review"]').first()
    await reviewer.getByTestId('step-toggle').click()
    await reviewer.getByTestId('tab-verdict').click()
    await expect(page.getByTestId('verdict-view')).toBeVisible()
  })

  test('unknown run shows the not-found state; hash deep links open a step', async ({ page, request }) => {
    await page.goto(rp('/runs/9/99'))
    await expect(page.getByText('Run not found')).toBeVisible()

    await ready(request, 9)
    await waitForRun(request, 9)
    await page.goto(rp('/runs/9/1#step-01-start'))
    await expect(page.getByTestId('run-view')).toBeVisible()
    await expect(page.locator('#step-01-start')).toBeVisible({ timeout: 30_000 })
  })
})

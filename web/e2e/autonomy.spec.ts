// #623: the autonomy dial on a 360 px phone. Triage a ticket at level 1 ("Ask me everything"), answer the Planner's
// question with one tap on an option, and see the run go on. Creates its own ticket (an untriaged one that the fake
// agent turns into a question with options), so no seeded issue is touched.
import { expect, test } from '@playwright/test'
import { api, card, noHorizontalScroll, rp, wp } from './helpers'

test.use({ viewport: { width: 360, height: 740 } })

test('triage at level 1, answer the question with one tap on 360 px, the run goes on', async ({ page, request }) => {
  const made = await request.post(`${api()}/issues`, {
    data: { title: 'Pick a transport [fake:ask-options]', body: 'Live updates need a transport. [fake:board=default]', start: false, workflow: null },
  })
  expect(made.status(), await made.text()).toBeLessThan(300)
  const { number } = (await made.json()) as { number: number }

  // triage: the level control is there, the board default is preselected, level 1 is one tap away
  await page.goto(rp(`/triage/${number}`))
  await expect(page.getByTestId('triage-suggested')).toBeVisible({ timeout: 60_000 })
  const level1 = page.getByTestId('autonomy-1')
  await expect(level1).toBeVisible()
  expect((await level1.boundingBox())!.height).toBeGreaterThanOrEqual(44)
  expect(await noHorizontalScroll(page)).toBe(true)
  await level1.click()
  await expect(level1).toHaveAttribute('aria-checked', 'true')
  await page.getByTestId('triage-primary').click()
  await expect.poll(async () => (await request.get(`${api()}/issues/${number}/autonomy`)).json(), { timeout: 30_000 }).toMatchObject({ level: 1, effective: 1 })

  // the ticket is in the Backlog: start it, the Planner asks
  const moved = await request.post(`${api()}/issues/${number}/move`, { data: { to: 'ready', workflow: 'default' } })
  expect(moved.status(), await moved.text()).toBeLessThan(300)
  await page.goto(wp())
  await expect.poll(async () => card(page, number).getAttribute('data-column'), { timeout: 60_000 }).toBe('review')
  const chip = page.getByTestId('chip-review')
  await chip.scrollIntoViewIfNeeded()
  await chip.click()
  await page.getByTestId('column-review').getByTestId(`card-${number}`).getByTestId(`answer-${number}`).click()

  // the questions view: options are buttons (the pick comes last, #1474), no sideways scroll, one tap answers
  const panel = page.getByTestId('review-panel')
  await expect(panel).toBeVisible()
  const sse = panel.getByTestId('option-0-sse')
  await expect(sse).toBeVisible()
  await expect(panel.getByTestId('pick-0')).toContainText('mifal would pick: SSE')
  expect((await sse.boundingBox())!.height).toBeGreaterThanOrEqual(44)
  expect(await panel.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true) // the sheet itself does not scroll sideways
  await sse.click()
  await expect(sse).toHaveAttribute('aria-pressed', 'true')
  await panel.getByTestId('review-send').click()
  await expect(panel).toHaveCount(0)

  // the run goes past the Planner and on to the end
  await expect.poll(async () => card(page, number).getAttribute('data-column'), { timeout: 90_000 }).toBe('done')
})

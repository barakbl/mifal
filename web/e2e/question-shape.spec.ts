// #1474: a question with 4 answers has one shape: the label stands out, "You get" and "The catch" are below it, the whole
// row can be tapped, nothing scrolls sideways, and at 360 px the context and the first answer fit on one screen. At 360,
// unfolded iPhone (951x669) and desktop, light and dark. Creates its own ticket (a Planner that asks the example question
// at autonomy 2), so no seeded issue is touched.
import { expect, test, type Page } from '@playwright/test'
import { api, claimToBacklog, noHorizontalScroll, rp, setAutonomy } from './helpers'

const SIZES = [
  { name: '360', width: 360, height: 780 },
  { name: 'unfolded iPhone', width: 951, height: 669 },
  { name: 'desktop', width: 1440, height: 900 },
]

async function askedTicket(page: Page, request: import('@playwright/test').APIRequestContext): Promise<number> {
  const made = await request.post(`${api()}/issues`, {
    data: { title: 'Fewer turns for the Planner [fake:ask-four]', body: 'A new test. [fake:board=default]', start: false, workflow: null },
  })
  expect(made.status(), await made.text()).toBeLessThan(300)
  const { number } = (await made.json()) as { number: number }
  await setAutonomy(request, number, 2)
  await claimToBacklog(request, number)
  const moved = await request.post(`${api()}/issues/${number}/move`, { data: { to: 'ready', workflow: 'default' } })
  expect(moved.status(), await moved.text()).toBeLessThan(300)
  await expect
    .poll(async () => ((await (await request.get(`${api()}/runs?ticket=${number}`)).json()) as { status?: string }[])[0]?.status, { timeout: 90_000 })
    .toBe('waiting')
  void page
  return number
}

for (const size of SIZES) {
  for (const theme of ['light', 'dark'] as const) {
    test(`a question with four answers is readable at ${size.name}, ${theme}`, async ({ page, request }) => {
      await page.setViewportSize({ width: size.width, height: size.height })
      await page.emulateMedia({ colorScheme: theme })
      const number = await askedTicket(page, request)
      await page.goto(rp(`/runs/${number}/1#answer`))
      await page.evaluate((t) => { document.documentElement.classList.toggle('dark', t === 'dark') }, theme)
      const panel = page.getByTestId('review-panel')
      await expect(panel).toBeVisible()

      // the label is above "You get" and "The catch", in one row that is one button
      const first = panel.getByTestId('option-0-count')
      await expect(first).toBeVisible()
      await expect(first).toContainText('Count it as a result')
      await expect(first).toContainText('You get:')
      await expect(first).toContainText('The catch:')
      const label = await first.getByText('Count it as a result').boundingBox()
      const get = await first.getByText('You get:').boundingBox()
      const catchBox = await first.getByText('The catch:').boundingBox()
      expect(label!.y).toBeLessThan(get!.y)
      expect(get!.y).toBeLessThan(catchBox!.y)
      expect((await first.boundingBox())!.height).toBeGreaterThanOrEqual(44)
      await expect(panel.getByTestId('recommended-0')).toHaveCount(0)
      await expect(panel.getByTestId('pick-0')).toContainText('mifal would pick: Count it as a result, because')

      // the parts come in order
      const where = await panel.getByTestId('question-0-where').boundingBox()
      const question = await panel.getByTestId('question-0-question').boundingBox()
      expect(where!.y).toBeLessThan(question!.y)
      expect(question!.y).toBeLessThan(label!.y)

      // a tap at the edge of the row (not on its text) selects it
      const box = (await panel.getByTestId('option-0-retry').boundingBox())!
      await panel.getByTestId('option-0-retry').click({ position: { x: 3, y: box.height - 4 } })
      await expect(panel.getByTestId('option-0-retry')).toHaveAttribute('aria-pressed', 'true')

      expect(await noHorizontalScroll(page)).toBe(true)
      expect(await panel.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true)

      if (size.width === 360 && theme === 'light') {
        // from "Where we are" to the end of the first answer fits into the visible scroll area of the sheet
        const scroll = panel.locator('div.overflow-y-auto').first()
        const area = (await scroll.boundingBox())!
        const top = (await panel.getByTestId('question-0-where').boundingBox())!.y
        const end = (await first.boundingBox())!.y + (await first.boundingBox())!.height
        expect(end - top).toBeLessThanOrEqual(area.height)
      }
    })
  }
}

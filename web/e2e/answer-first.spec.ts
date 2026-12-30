// #1473: "answer first". The question form (no mark, no fixed order, one sentence in words, "I'm not sure, show me") and the
// second screen (one try to convince, "Keep mine" and "Switch" equally large) at 360 px, an unfolded iPhone (951x669) and
// desktop, light and dark. The ticket and its waiting run are real (a fake Planner that asks the example question); the
// answer round is put into the answers of the step and picks routes by the page (`page.route`), because turning the repo
// setting on would change every other spec that runs on the shared server at the same time. The server side is in
// server/tests/test_blind_pick*.py.
import { expect, test, type Page, type Route } from '@playwright/test'
import { api, claimToBacklog, noHorizontalScroll, rp, setAutonomy } from './helpers'

// a route handler that calls route.fetch() must not outlive the test ("route.fetch: Test ended")
test.afterEach(async ({ page }) => {
  await page.unrouteAll({ behavior: 'ignoreErrors' })
})

const SIZES = [
  { name: '360', width: 360, height: 780 },
  { name: 'unfolded iPhone', width: 951, height: 669 },
  { name: 'desktop', width: 1440, height: 900 },
]

async function askedTicket(request: import('@playwright/test').APIRequestContext): Promise<number> {
  const made = await request.post(`${api()}/issues`, {
    data: { title: 'Answer first on a phone [fake:ask-four]', body: 'A new test. [fake:board=default]', start: false, workflow: null },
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
  return number
}

const ORDER = ['stop', 'retry', 'count', 'leave'] // a fixed shuffle: the recommended answer ("count") is not first

/** The step answers the question as the server serves it with a round: no pick, the stored order, the round's state. */
async function mockRound(page: Page, state: () => 'first' | 'compare') {
  await page.route((u) => /\/api\/repos\/alpha\/runs\/\d+\/1\/steps\/[^/]+$/.test(u.pathname), async (route: Route) => {
    const res = await route.fetch()
    const body = (await res.json()) as { review?: { kind: string; question_items?: { id: string; recommended: string | null; recommended_why: string; options: { id: string }[] }[]; picks?: unknown } }
    if (body.review?.kind === 'questions' && body.review.question_items?.length) {
      for (const q of body.review.question_items) {
        q.recommended = null
        q.recommended_why = ''
        q.options.sort((a, b) => ORDER.indexOf(a.id) - ORDER.indexOf(b.id))
      }
      body.review.picks = { round: 1, state: state(), assistant_state: 'open', measured: true, questions: [{ id: body.review.question_items[0].id, order: ORDER, not_sure: false, reason: null, first: null }] }
    }
    await route.fulfill({ response: res, json: body })
  })
  await page.route((u) => /\/review\/picks$/.test(u.pathname), (route) => route.fulfill({
    json: {
      round: 1, state: 'compare', assistant_state: 'open', measured: true, earlier: [],
      questions: [{
        id: 'q1', question: 'What should count when a side runs out of turns?', order: ORDER,
        options: ORDER.map((id) => ({ id, label: id, you_get: '', catch: '' })),
        first: { question: 'q1', option: 'retry' }, final: null,
        mifal: { option: 'count', why: 'running out of turns is what this test should find.', catch: 'it costs more and takes longer.' },
        assistant: null, not_sure: false, reason: null, not_counted: null, owner_you_get: 'less bad luck in the result.', differs: true,
      }],
    },
  }))
}

for (const size of SIZES) {
  for (const theme of ['light', 'dark'] as const) {
    test(`answer first: the question and the second screen are easy to use at ${size.name}, ${theme}`, async ({ page, request }) => {
      await page.setViewportSize({ width: size.width, height: size.height })
      await page.emulateMedia({ colorScheme: theme })
      const number = await askedTicket(request)
      let state: 'first' | 'compare' = 'first'
      await mockRound(page, () => state)
      await page.route((u) => /\/review\/picks\/first$/.test(u.pathname), (route) => { state = 'compare'; return route.fulfill({ json: { round: 1, state: 'compare', questions: [] } }) })
      await page.goto(rp(`/runs/${number}/1#answer`))
      await page.evaluate((t) => { document.documentElement.classList.toggle('dark', t === 'dark') }, theme)
      const panel = page.getByTestId('review-panel')
      await expect(panel).toBeVisible()

      // the mark has words, and nothing says which answer is mifal's
      await expect(panel.getByTestId('answer-first-note')).toContainText('Your pick first. mifal’s pick comes after.')
      await expect(panel.getByTestId('recommended-0')).toHaveCount(0)
      await expect(panel.getByTestId('pick-0')).toHaveCount(0)
      await expect(panel.getByText('mifal would pick')).toHaveCount(0)
      await expect(panel.getByText('Recommended')).toHaveCount(0)
      const ids = await panel.locator('[data-testid^="option-0-"]:not([data-testid="option-0-other"])').evaluateAll((els) => els.map((e) => e.getAttribute('data-testid')!.replace('option-0-', '')))
      expect(ids).toEqual(ORDER)

      // one thumb: every answer and "I'm not sure, show me" is at least 44 px high
      for (const id of ORDER) expect((await panel.getByTestId(`option-0-${id}`).boundingBox())!.height).toBeGreaterThanOrEqual(44)
      await panel.getByTestId('not-sure-0').scrollIntoViewIfNeeded()
      expect((await panel.getByTestId('not-sure-0').boundingBox())!.height).toBeGreaterThanOrEqual(44)
      expect(await noHorizontalScroll(page)).toBe(true)

      // a pick that is not mifal's goes to the second screen
      await panel.getByTestId('option-0-retry').click()
      await panel.getByTestId('review-send').click()
      const picks = panel.getByTestId('picks-screen')
      await expect(picks).toBeVisible()
      await expect(panel.getByTestId('picks-mifal-q1')).toContainText('Why: running out of turns')
      const keep = panel.getByTestId('keep-q1')
      const swap = panel.getByTestId('switch-mifal-q1')
      await keep.scrollIntoViewIfNeeded()
      const [kb, sb] = [(await keep.boundingBox())!, (await swap.boundingBox())!]
      expect(Math.round(kb.width)).toBe(Math.round(sb.width))
      expect(Math.round(kb.height)).toBe(Math.round(sb.height))
      expect(kb.height).toBeGreaterThanOrEqual(44)
      await expect(picks.getByText(/are you sure/i)).toHaveCount(0)
      expect(await noHorizontalScroll(page)).toBe(true)
    })
  }
}

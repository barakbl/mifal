// #1067: the review card in the Inbox, on a real parked run of the fake backend (`MIFAL_FAKE`): a ticket whose fake Coder
// says a criterion does not apply is held by the "not done" gate, so the run waits for the owner with a real review, a real
// `GET /review/coder-model` preset, a real estimate and a real `POST /review/answer`. Only the manager's decision is added
// to the attention list by the test: the manager is off for the shared e2e repo (turning it on would turn every other
// spec's failed run into a manager item), and its agent answer needs a paid run outside fake mode.
import { expect, test } from '@playwright/test'
import { addFakeIssue, api, noHorizontalScroll, ownIssue } from './helpers'

// a route handler that calls route.fetch() must not outlive the test ("route.fetch: Test ended")
test.afterEach(async ({ page }) => {
  await page.unrouteAll({ behavior: 'ignoreErrors' })
})

const BASE_ISSUE = 70 // belongs to this spec (see the ownership list in global-setup.ts); a retry uses 1070

interface Summary { seq: number; status: string }

test('the review card on a parked run: open at 360 px, switch to Opus on a desktop, send back', async ({ page, request }, testInfo) => {
  test.setTimeout(150_000)
  const ISSUE = ownIssue(BASE_ISSUE, testInfo)
  addFakeIssue(ISSUE, 'Fix the export dates', ['bug'])
  // the issue is synced from the fake GitHub on the next poll, and the repo may still be reopening at the start
  await expect.poll(async () => (await request.post(`${api()}/issues/${ISSUE}/move`, { data: { to: 'ready', workflow: 'default' } })).status(), { timeout: 30_000 }).toBeLessThan(300)
  // the run parks at "Not done?": the coder-model preset answers 409 until then
  await expect.poll(async () => (await request.get(`${api()}/issues/${ISSUE}/review/coder-model`)).status(), { timeout: 90_000 }).toBe(200)
  const runs = (await (await request.get(`${api()}/runs?ticket=${ISSUE}`)).json()) as Summary[]
  const seq = runs.sort((a, b) => b.seq - a.seq)[0].seq

  const item = {
    id: `mg-${ISSUE}`, kind: 'manager', repo: 'alpha', repo_name: 'alpha', workflow: 'default', issue_number: ISSUE, title: 'Fix the export dates', run_seq: seq,
    since: new Date(Date.now() - 600_000).toISOString(), summary: 'The Coder changed a doc but not the export code, so the dates still print three ways.',
    action: 'manager_apply', link: `/r/alpha/runs/${ISSUE}/${seq}`, problem_key: `e2e-${ISSUE}`, cause: 'skill',
    usual_choice: 'You picked Merge anyway in 3 of the last 4', forecast: null,
    options: [
      { index: 0, label: 'Merge anyway', why: 'The doc change is harmless.', action: 'merge', recommended: false },
      { index: 1, label: 'Send back to the Coder', why: 'A stronger model should change the export code.', action: 'send_back', recommended: true, note: 'Change the export code, not only the docs.' },
    ],
  }
  await page.route('**/api/attention*', async (route) => {
    const res = await route.fetch()
    const list = (await res.json()) as { items: unknown[]; counts: { total: number; by_kind: Record<string, number>; by_repo: Record<string, number> } }
    await route.fulfill({ response: res, json: { ...list, items: [item, ...list.items], counts: { ...list.counts, total: list.counts.total + 1 } } })
  })

  // a phone: the five parts, no sideways scroll, 44 px buttons
  await page.setViewportSize({ width: 360, height: 740 })
  await page.goto('/inbox')
  const card = page.getByTestId('review-card').first()
  await expect(card).toBeVisible()
  await expect(card.getByTestId('review-card-cause')).toContainText('Needs a stronger Coder')
  await expect(card.getByTestId('review-card-usual')).toContainText('3 of the last 4')
  expect(await noHorizontalScroll(page)).toBe(true)
  for (const b of await card.getByTestId('manager-option').all()) expect((await b.boundingBox())!.height).toBeGreaterThanOrEqual(44)

  // a desktop: open the send-back panel (the preset is the server's), switch to Opus, send
  await page.setViewportSize({ width: 1280, height: 800 })
  await card.getByRole('button', { name: `Send back to the Coder for #${ISSUE}` }).click()
  await expect(card.getByTestId('review-card-note')).toHaveValue('Change the export code, not only the docs.')
  await expect(card.getByTestId('review-card-estimate')).toBeVisible()
  await card.getByTestId('review-card-model-opus').check({ force: true })
  expect(await noHorizontalScroll(page)).toBe(true)
  const sent = page.waitForRequest((r) => r.url().endsWith(`/issues/${ISSUE}/review/answer`) && r.method() === 'POST')
  await card.getByTestId('review-card-send-button').click()
  expect((await sent).postDataJSON()).toMatchObject({ answers: ['coder'], note: 'Change the export code, not only the docs.', model: 'opus' })

  // the real run left the review: it goes back to the Coder
  await expect.poll(async () => (await request.get(`${api()}/issues/${ISSUE}/review/coder-model`)).status(), { timeout: 30_000 }).toBe(409)
})

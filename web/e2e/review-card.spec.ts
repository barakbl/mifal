// #1067: the review card in the Inbox. The attention list and the model preset are served by the test (a parked "not done"
// run with a manager decision needs a paid model run to produce); the page, the toggle and the Send request are real.
import { expect, test } from '@playwright/test'
import { noHorizontalScroll } from './helpers'

const EST = { from_usd: 0.72, to_usd: 3.14, basis: 'history', from_samples: 30, to_samples: 30, cheaper: false }
const ITEM = {
  id: 'mg-1', kind: 'manager', repo: 'alpha', repo_name: 'alpha', workflow: 'default', issue_number: 7, title: 'Paginate the table', run_seq: 1,
  since: '2026-12-01T09:00:00Z', summary: 'The Coder fixed the paging but the empty list still crashes. Two rounds came back with the same finding.',
  action: 'manager_apply', link: '/r/alpha/runs/7/1', problem_key: 'k1', cause: 'skill', usual_choice: 'You picked Merge anyway in 3 of the last 4', forecast: null,
  options: [
    { index: 0, label: 'Merge anyway', why: 'The crash is rare.', action: 'merge', recommended: false },
    { index: 1, label: 'Send back to the Coder', why: 'A stronger model should get it.', action: 'send_back', recommended: true, note: 'Handle the empty list.', bad: ['About one more round'] },
  ],
}

for (const size of [{ width: 360, height: 740 }, { width: 1280, height: 800 }]) {
  test(`the review card at ${size.width} px: open, switch to Opus, send back`, async ({ page }) => {
    await page.setViewportSize(size)
    let sent: unknown = null
    await page.route('**/api/attention*', (route) => route.fulfill({ json: { items: [ITEM], counts: { total: 1, by_kind: { manager: 1 }, by_repo: { alpha: 1 } } } }))
    await page.route('**/api/repos/alpha/issues/7/review/coder-model', (route) => route.fulfill({ json: { preset: { model: 'sonnet', effort: 'medium' }, why: 'Try the same model once more.', current: { model: 'sonnet', effort: 'medium' }, estimate: EST } }))
    await page.route('**/api/repos/alpha/issues/7/model/estimate*', (route) => route.fulfill({ json: { ...EST, to_usd: 3.14 } }))
    await page.route('**/api/repos/alpha/issues/7/review/answer', (route) => {
      sent = route.request().postDataJSON()
      return route.fulfill({ json: {} })
    })
    await page.goto('/inbox')
    const card = page.getByTestId('review-card')
    await expect(card).toBeVisible()
    await expect(card.getByTestId('review-card-cause')).toContainText('Needs a stronger Coder')
    await expect(card.getByTestId('review-card-usual')).toContainText('3 of the last 4')
    expect(await noHorizontalScroll(page)).toBe(true)
    for (const b of await card.getByTestId('manager-option').all()) expect((await b.boundingBox())!.height).toBeGreaterThanOrEqual(size.width < 500 ? 44 : 30)

    await card.getByRole('button', { name: 'Send back to the Coder for #7' }).click()
    await expect(card.getByTestId('review-card-note')).toHaveValue('Handle the empty list.')
    await card.getByTestId('review-card-model-opus').check({ force: true })
    await expect(card.getByTestId('review-card-estimate')).toContainText('with Opus')
    expect(await noHorizontalScroll(page)).toBe(true)
    await card.getByTestId('review-card-send-button').click()
    await expect(page.getByTestId('inbox-result')).toContainText('back to the Coder')
    expect(sent).toEqual({ answers: ['coder'], note: 'Handle the empty list.', model: 'opus', effort: 'medium' })
  })
}

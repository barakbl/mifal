import { test, expect, type Page } from '@playwright/test'
import { noHorizontalScroll, wp } from './helpers'

// The merge queue (docs/merge-stage.md): a line of 3 shown on the cards and in the strip above the board.
// The /board response is rewritten, so no real merge runs. Screenshots go to test-results/.

interface BoardJson {
  columns: { id: string; kind: string }[]
  cards: Record<string, unknown>[]
  [k: string]: unknown
}

async function mockLine(page: Page) {
  await page.route('**/api/repos/alpha/workflows/default/board', async (route) => {
    try {
      const res = await route.fetch()
      const b = (await res.json()) as BoardJson
      const done = b.columns.find((c) => c.kind === 'done')?.id ?? 'done'
      const started = new Date(Date.now() - 4 * 60_000).toISOString()
      // a full card of its own: the board has none when no ticket is on it (an unclaimed ticket shows only on Triage, #522)
      const base = {
        number: 0, title: '', url: '', state: 'open', labels: [], author: 'octocat', assignees: [], created_at: started, updated_at: started,
        column: done, queue_pos: null, run: null, feedback_pending: false, workflow_id: 'default', needs_workflow: false, ...(b.cards[0] ?? {}),
      }
      b.merge_enabled = true
      b.merge_turn_seconds = [540, 600, 660, 600]
      b.cards = [
        { ...base, number: 330, title: 'Fix the login redirect', column: done, labels: [], run: null, merge_state: 'merging', merge_step: 'ci', merge_step_started_at: started, merge_line_pos: 1, merge_detail: 'Waiting for CI: test · 4m' },
        { ...base, number: 331, title: 'Add the export button', column: done, labels: [], run: null, merge_state: 'train', merge_step: 'queued', merge_line_pos: 2, merge_line_after: 330, merge_detail: 'In line, #2, after #330' },
        { ...base, number: 332, title: 'Speed up the board query', column: done, labels: [], run: null, merge_state: 'train', merge_step: 'queued', merge_line_pos: 3, merge_line_after: 331, merge_detail: 'In line, #3, after #331' },
      ]
      await route.fulfill({ response: res, json: b })
    } catch {
      /* the test finished while a refetch was in flight */
    }
  })
}

test.afterEach(async ({ page }) => {
  await page.unrouteAll({ behavior: 'ignoreErrors' })
})

test.describe('merge queue', () => {
  test('a line of 3: the step, the places in line and the strip', async ({ page, isMobile }) => {
    await mockLine(page)
    await page.goto(wp())
    await expect(page.getByTestId('merge-queue-strip')).toBeVisible()
    if (isMobile) {
      await expect(page.getByTestId('merge-queue-summary')).toContainText('Merge queue: 3 · #330 in CI 4m')
      await page.getByTestId('merge-queue-toggle').click()
    } else {
      await expect(page.getByTestId('merge-queue-item-331')).toContainText('#331')
    }
    await expect(page.getByTestId('merge-queue-item-332')).toBeVisible()
    await page.getByTestId('merge-queue-item-332').click()
    const done = page.getByTestId('card-330')
    await done.scrollIntoViewIfNeeded()
    await expect(page.getByTestId('merge-step-text-330')).toContainText('CI: test · 4m of ~10m')
    await expect(page.getByTestId('merge-line-331')).toContainText('Queued · 2nd (after #330)')
    await expect(page.getByTestId('merge-line-332')).toContainText('Queued · 3rd (after #331)')
    expect(await noHorizontalScroll(page)).toBe(true)
    await page.screenshot({ path: `test-results/merge-queue-${isMobile ? 'mobile' : 'desktop'}.png` })
  })
})

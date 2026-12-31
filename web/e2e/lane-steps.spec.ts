// The steps of a lane on the run page (#1583): the Coder builds them one by one; the run page lists them under its row.
// The run API is stubbed; the server side is covered by server/tests/test_umbrella_lane_steps.py.
import { expect, test } from '@playwright/test'
import { buildRun, buildSteps, stepDetail } from '../src/features/runs/fixtures'
import type { LaneStep, RunDetail } from '../src/lib/api/types'
import { noHorizontalScroll, rp } from './helpers'

const TICKET = '1583'
const VIEWPORTS = [{ name: '360', width: 360, height: 780 }, { name: 'desktop', width: 1280, height: 860 }] as const

function laneStep(n: number, over: Partial<LaneStep>): LaneStep {
  return { n, title: '', status: 'pending', step: '03-coder', before: null, commit: null, session_done: false, summary: '', handoff: null, started_at: null, finished_at: null, duration_ms: null, cost_usd: 0, ...over }
}

test.describe('the steps of a lane', () => {
  test.skip(({ isMobile }) => isMobile, 'it resizes to 360 px itself')

  for (const theme of ['dark', 'light'] as const) {
    test(`are listed under the Coder, at 360 px and on a desktop (${theme})`, async ({ page }) => {
      const steps = buildSteps()
      const coder = steps.find((s) => s.node_type === 'agent' && s.role === 'coder') ?? steps[2]
      const lane = [
        laneStep(1, { title: 'Post page', status: 'succeeded', step: coder.id, commit: '0600dbc0f1a2b3c4d5e6', duration_ms: 1_200_000, cost_usd: 2.4 }),
        laneStep(2, { title: 'Move a note that has a long name which has to wrap on a phone (#72)', status: 'running', step: coder.id, started_at: new Date(Date.now() - 90_000).toISOString(), cost_usd: 0.35 }),
        laneStep(3, { title: 'Last', step: coder.id }),
      ]
      const detail = buildRun({ ticket: TICKET, seq: 1, status: 'running', lane_steps: lane, issue: { number: 1583, title: 'Lane', url: '' }, branch: 'mifal/issue-1583' }, steps)
      const json = (body: unknown) => (route: { fulfill: (o: { json: unknown }) => Promise<void> }) => route.fulfill({ json: body })
      await page.route(`**/api/repos/alpha/runs/${TICKET}/1`, json(detail satisfies RunDetail))
      await page.route(`**/api/repos/alpha/runs?ticket=${TICKET}`, json([]))
      await page.route(`**/api/repos/alpha/runs/${TICKET}/1/events`, json([]))
      await page.route(new RegExp(`/api/repos/alpha/runs/${TICKET}/1/steps/[^/]+$`), (route) => {
        const id = decodeURIComponent(route.request().url().split('/steps/')[1])
        return route.fulfill({ json: stepDetail(detail.record.steps.find((s) => s.id === id)!, {}) })
      })
      await page.emulateMedia({ colorScheme: theme })
      await page.goto(rp(`/runs/${TICKET}/1`))
      await page.evaluate((t) => { document.documentElement.classList.toggle('dark', t === 'dark') }, theme)
      for (const v of VIEWPORTS) {
        await page.setViewportSize({ width: v.width, height: v.height })
        const list = page.getByTestId('lane-steps')
        await expect(list).toBeVisible()
        await expect(list.getByTestId('lane-step')).toHaveCount(3)
        await expect(list.getByTestId('lane-step').nth(1)).toContainText('2. Move a note')
        expect(await noHorizontalScroll(page)).toBe(true)
        const small = await list.getByTestId('lane-step').nth(1).evaluate((el) => Math.min(...[...el.querySelectorAll('span')].map((s) => parseFloat(getComputedStyle(s).fontSize)).filter((n) => n > 0)))
        expect(small).toBeGreaterThanOrEqual(12)
      }
    })
  }
})

// Safety net in the dev workflow (#693): "Net first" on a refactor ticket (R23, R24) and the "Safety net check" step of
// a dev run (R25 to R28). The run API is stubbed per state so every state is exact; the server side is covered by
// server/tests/test_net_node.py and test_net_check.py.
import fs from 'node:fs'
import path from 'node:path'
import { expect, test, type Page } from '@playwright/test'
import { buildRun, buildSteps, stepDetail } from '../src/features/runs/fixtures'
import type { RunDetail, StepRecord } from '../src/lib/api/types'
import { rp } from './helpers'

const SHOTS = process.env.MIFAL_SPEC_SHOTS_DIR || 'test-results/spec-shots'
const VIEWPORTS = [{ name: '360', width: 360, height: 780 }, { name: 'desktop', width: 1280, height: 860 }] as const
const THEMES = ['light', 'dark'] as const
const TICKET = '693'

type Details = Record<string, unknown>

/** A short run: start, planner, [Net first], coder, run tests, [Safety net check], with the net step in the given state. */
function runWith(kind: 'net' | 'net_first', status: 'succeeded' | 'failed', summary: string, details: Details, frozen = false) {
  const base = buildSteps()
  const [start, planner, coder, , , tests] = base
  const net: StepRecord = {
    ...tests, id: kind === 'net' ? '06-safety-net-check' : '03-net-first', index: kind === 'net' ? 6 : 3, node_id: kind === 'net' ? 'n_net' : 'n_net_first',
    node_name: kind === 'net' ? 'Safety net check' : 'Net first', node_type: 'check', check_kind: kind, check_source: null, check_id: null, check_path: null,
    status, outcome: status === 'succeeded' ? 'pass' : 'fail', summary, parents: [coder.id], via_edge: null, baseline: null,
  }
  const steps =
    kind === 'net'
      ? [start, planner, coder, { ...tests, id: '05-run-tests', index: 5 }, net]
      : [start, planner, net, ...(status === 'succeeded' ? [{ ...coder, id: '04-coder', index: 4 }] : [])]
  const detail = buildRun({ ticket: TICKET, seq: 1, status: status === 'failed' && kind === 'net_first' ? 'waiting' : 'succeeded', retries: {}, net_frozen: frozen,
    issue: { number: 693, title: kind === 'net' ? 'Paginate the issues endpoint' : 'Refactor the issues module', url: '' }, branch: 'mifal/issue-693' }, steps)
  const result = { status: status === 'succeeded' ? 'pass' : 'fail', summary, details, exit_code: null, duration_ms: 1200, error: null }
  return { detail, net, result }
}

async function stub(page: Page, state: ReturnType<typeof runWith>) {
  const { detail, net, result } = state
  const json = (body: unknown) => (route: { fulfill: (o: { json: unknown }) => Promise<void> }) => route.fulfill({ json: body })
  await page.route(`**/api/repos/alpha/runs/${TICKET}/1`, json(detail satisfies RunDetail))
  await page.route(`**/api/repos/alpha/runs?ticket=${TICKET}`, json([]))
  await page.route(`**/api/repos/alpha/runs/${TICKET}/1/events`, json([]))
  await page.route(new RegExp(`/api/repos/alpha/runs/${TICKET}/1/steps/[^/]+$`), (route) => {
    const id = decodeURIComponent(route.request().url().split('/steps/')[1])
    const step = detail.record.steps.find((s) => s.id === id)!
    return route.fulfill({ json: stepDetail(step, step.id === net.id ? { result: result as never, output: null } : {}) })
  })
}

function record(shot: { requirement: string; screen: string; state: string; viewport: string; theme: string; file: string }) {
  const index = path.join(SHOTS, 'index.json')
  const cur = fs.existsSync(index) ? (JSON.parse(fs.readFileSync(index, 'utf8')) as { shots: (typeof shot)[] }) : { shots: [] }
  cur.shots = [...cur.shots.filter((s) => s.file !== shot.file || s.requirement !== shot.requirement), shot]
  fs.writeFileSync(index, JSON.stringify(cur, null, 1))
}

/** Open the run page on the net step, then screenshots: 360 and desktop, light and dark. */
async function shoot(page: Page, state: ReturnType<typeof runWith>, requirement: string, screen: string, shown: string) {
  await stub(page, state)
  await page.goto(rp(`/runs/${TICKET}/1`))
  const row = page.locator(`[data-testid="step-row"][data-step="${state.net.id}"]`)
  await expect(row).toBeVisible()
  const toggle = row.getByTestId('step-toggle')
  if ((await toggle.getAttribute('aria-expanded')) !== 'true') await toggle.click()
  await expect(row.getByTestId(shown)).toBeVisible()
  for (const v of VIEWPORTS) {
    for (const theme of THEMES) {
      await page.setViewportSize({ width: v.width, height: v.height })
      await page.emulateMedia({ colorScheme: theme })
      await page.evaluate((t) => { document.documentElement.classList.toggle('dark', t === 'dark') }, theme)
      await row.scrollIntoViewIfNeeded()
      await expect(row.getByTestId(shown)).toBeVisible()
      // nothing overflows sideways at any width
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1)).toBe(true)
      const file = `${screen}/${v.name}-${theme}.png`
      fs.mkdirSync(path.dirname(path.join(SHOTS, file)), { recursive: true })
      await page.screenshot({ path: path.join(SHOTS, file), fullPage: true })
      record({ requirement, screen: screen.split('--')[0], state: screen.split('--')[1], viewport: v.name, theme, file })
    }
  }
}

test.describe('safety net in the dev workflow', () => {
  test.describe.configure({ mode: 'serial' }) // the tests merge into one shots index.json
  test.skip(({ isMobile }) => isMobile, 'it resizes to 360 px itself')

  test('R23 Net first: building the area net', async ({ page }) => {
    const state = runWith('net_first', 'failed', 'Building the area net (#702): the Coder starts when it has reached its targets: answer when it is ready',
      { state: 'building', net: 702, files: ['src/api/issues.py', 'src/api/pagination.py'] })
    await shoot(page, state, 'R23', 'net-first--building', 'net-first-building')
    await expect(page.getByTestId('net-first-building')).toContainText('Building the area net')
  })

  test('R24 Net first: net ready (Coder started, net frozen)', async ({ page }) => {
    const state = runWith('net_first', 'succeeded', 'Net ready (#702): the Coder starts, the net is frozen',
      { state: 'ready', net: 702, files: ['src/api/issues.py', 'src/api/pagination.py'] }, true)
    await shoot(page, state, 'R24', 'net-first--ready', 'net-first-ready')
    await expect(page.getByTestId('net-first-ready')).toContainText('Net ready · Coder started · net frozen')
    await expect(page.getByTestId('net-frozen-chip')).toBeVisible()
  })

  test('R25 Safety net check: passed (affected scenarios listed)', async ({ page }) => {
    const affected = ['issues-list.spec.ts', 'issues-create.spec.ts', 'pagination/cursor.spec.ts']
    const state = runWith('net', 'succeeded', '3 scenarios passed', { affected, broken: [], new_surfaces: [], behavior_changes: [], unexplained: [], frozen_violations: [], fallback: '' })
    await shoot(page, state, 'R25', 'net-check--passed', 'net-passed')
    await expect(page.getByTestId('net-affected').locator('li')).toHaveCount(3)
  })

  test('R26 Safety net check: a scenario broke (back to the Coder)', async ({ page }) => {
    const state = runWith('net', 'failed', 'A scenario broke: issues-list.spec.ts', {
      affected: ['issues-list.spec.ts', 'issues-create.spec.ts'], broken: ['issues-list.spec.ts'], new_surfaces: [], behavior_changes: [], unexplained: [], frozen_violations: [], fallback: '',
    })
    await shoot(page, state, 'R26', 'net-check--broken', 'net-broken')
    await expect(page.getByTestId('net-broken')).toContainText('back to the Coder')
  })

  test('R27 Safety net check: a new surface without a scenario (back to the Coder)', async ({ page }) => {
    const state = runWith('net', 'failed', 'A new surface has no scenario: http_route:/api/issues/export', {
      affected: ['issues-list.spec.ts'], broken: [], new_surfaces: ['http_route:/api/issues/export'], behavior_changes: [], unexplained: [], frozen_violations: [], fallback: '',
    })
    await shoot(page, state, 'R27', 'net-check--new-surface', 'net-new-surface')
    await expect(page.getByTestId('net-new-surface')).toContainText('back to the Coder')
  })

  test('R28 Safety net check: behavior change noted (scenario updated, for the reviewers)', async ({ page }) => {
    const state = runWith('net', 'succeeded', '2 scenarios passed; behavior change noted (1 scenario updated)', {
      affected: ['issues-list.spec.ts', 'issues-create.spec.ts'], broken: [], new_surfaces: [], unexplained: [], frozen_violations: [], fallback: '',
      behavior_changes: [{ scenario: 'issues-list.spec.ts', reason: 'The list is sorted by name now, as the ticket asks.' }],
    })
    await shoot(page, state, 'R28', 'net-check--behavior-change', 'net-behavior-change')
    await expect(page.getByTestId('net-behavior-change-item')).toContainText('sorted by name')
  })
})

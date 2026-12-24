// Phase 5 end to end (docs/research-review.md): templates per type, planner risk, research swarm, user review.
// Issues 17-21 belong to this spec (see global-setup.ts); their titles steer the fake agent:
//   17 [fake:ask]       → Planner questions (2) → answer in the panel → Planner again → Done
//   18 [fake:research]  → Research swarm (3 agents) → Planner again → Done
//   19 [fake:noop]      → the Coder changes nothing → Verify task → note → Start → Planner again → Done
//   20 [fake:risk:high] → high risk badge on the card and the run page
//   21 [fake:ask]       → Close: nothing to do → issue closed, run succeeded, the card leaves the board
import { expect, test, type APIRequestContext, type Page } from '@playwright/test'
import { api, card, deleteWorkflow, devTemplateNodes, nodes, readFakeGithub, rp, setAutonomy, uniqueName, wp } from './helpers'

interface Summary { ticket: string; seq: number; status: string; risk: { level: string } | null; waiting_step: string | null }
interface StepRec { id: string; node_name: string; node_type: string; status: string; outcome: string | null; agents: { index: number; status: string }[] }

async function ready(request: APIRequestContext, n: number) {
  const res = await request.post(`${api()}/issues/${n}/move`, { data: { to: 'ready', workflow: 'default' } })
  expect(res.status(), await res.text()).toBeLessThan(300)
}

async function latestRun(request: APIRequestContext, n: number): Promise<Summary | undefined> {
  const runs = (await (await request.get(`${api()}/runs?ticket=${n}`)).json()) as Summary[]
  return runs.sort((a, b) => b.seq - a.seq)[0]
}

async function waitForStatus(request: APIRequestContext, n: number, status: string | RegExp, timeout = 90_000) {
  await expect.poll(async () => (await latestRun(request, n))?.status ?? 'none', { timeout }).toMatch(status)
}

async function steps(request: APIRequestContext, n: number, seq = 1): Promise<StepRec[]> {
  const detail = (await (await request.get(`${api()}/runs/${n}/${seq}`)).json()) as { record: { steps: StepRec[] } }
  return detail.record.steps
}

const reviewList = (page: Page) => page.getByTestId('list-review')

test.describe('phase 5', () => {
  test.skip(({ isMobile }) => isMobile, 'desktop')

  test('new workflow: pick the Development type, then its template card; the editor shows research and review nodes', async ({ page, request }) => {
    const name = uniqueName('p5tpl').toLowerCase()
    const templateNodes = await devTemplateNodes(request)
    await page.goto(rp('/workflows'))
    await page.getByTestId('new-workflow-button').click()
    await page.getByTestId('new-workflow-name').fill(name)
    await page.getByTestId('new-workflow-description').fill('Built from the Development template')
    await page.getByTestId('new-workflow-type').click()
    await page.getByTestId('type-option-dev').click()
    await expect(page.getByTestId('new-workflow-source-template')).toHaveAttribute('data-selected', 'true')
    const list = page.getByTestId('template-list')
    await expect(list).toBeVisible()
    const tpl = list.getByTestId('template-standard')
    await expect(tpl).toContainText('Development')
    await expect(tpl).toHaveAttribute('data-selected', 'true') // the type's only template is preselected
    await expect(tpl.getByTestId('template-thumbnail')).toBeVisible()
    await expect(tpl.getByTestId('thumb-node')).toHaveCount(templateNodes)
    await tpl.click()
    await page.getByTestId('new-workflow-submit').click()
    await expect(page).toHaveURL(new RegExp(`/workflows/${name}$`))
    try {
      await expect(nodes(page)).toHaveCount(templateNodes)
      const canvas = page.getByTestId('editor-canvas')
      await expect(canvas.locator('[data-node-type="research"]')).toHaveCount(1)
      await expect(canvas.locator('[data-node-type="review"]')).toHaveCount(2)
      // inspector: the research node's own settings, then a review node's instructions
      await canvas.locator('[data-node-type="research"]').click()
      await expect(page.getByTestId('research-help')).toBeVisible()
      await expect(page.getByTestId('inspector-research-model')).toBeVisible()
      await expect(page.getByTestId('inspector-allow-curl')).toBeVisible()
      await canvas.locator('[data-node-type="review"]').first().click()
      await expect(page.getByTestId('review-help')).toBeVisible()
      await expect(page.getByTestId('inspector-review-instructions')).toBeVisible()
    } finally {
      await deleteWorkflow(request, name)
    }
  })

  test('[fake:ask]: the card waits in Review with "Questions · 2", answered in the panel it continues to Done', async ({ page, request }) => {
    // at the default autonomy 3 the Planner's `ask` becomes `code`: only at 1 or 2 does the run wait for the answers
    await setAutonomy(request, 17, 2)
    await ready(request, 17)
    await page.goto(wp())
    const c = reviewList(page).getByTestId('card-17')
    await expect(c).toBeVisible({ timeout: 60_000 })
    await expect(c.getByTestId('review-17')).toContainText('Questions · 2')
    await expect(c.getByTestId('review-waiting')).toContainText(/waiting/)
    await expect(page.getByTestId('count-review')).not.toHaveText('0')
    // the waiting run holds no slot and shows on the workflow tab
    await expect(page.getByTestId('workflow-tab-review-default')).toBeVisible()

    await c.getByTestId('answer-17').click()
    const panel = page.getByTestId('review-panel')
    await expect(panel).toBeVisible()
    await expect(panel.getByTestId('review-form')).toHaveAttribute('data-kind', 'questions')
    await expect(panel.getByTestId('review-github')).toHaveAttribute('href', /#issuecomment-\d+$/)
    const send = panel.getByTestId('review-send')
    await expect(send).toBeDisabled()
    await panel.getByTestId('answer-0').fill('ISO 8601 (2026-11-21)')
    await panel.getByTestId('answer-1').fill('UTC everywhere')
    await expect(send).toBeEnabled()
    await send.click()
    await expect(panel).toHaveCount(0)

    await expect.poll(async () => card(page, 17).getAttribute('data-column'), { timeout: 90_000 }).toBe('done')
    const s = await steps(request, 17)
    const planners = s.filter((x) => x.node_name === 'Planner')
    expect(planners.map((p) => p.outcome)).toEqual(['ask', 'done'])
    expect(s.find((x) => x.node_type === 'review')).toMatchObject({ status: 'succeeded', outcome: 'answered' })
    // the run page shows the answered review
    await page.goto(rp('/runs/17/1'))
    const row = page.locator('[data-testid="step-row"][data-step$="-planner-questions"]')
    await row.getByTestId('step-toggle').click()
    await expect(row.getByTestId('review-answers')).toContainText('UTC everywhere')
    await expect(row.getByTestId('review-answered-by')).toContainText('Answered by you in mifal')
  })

  test('[fake:research]: the run view shows one research step with 3 agents, each with its own trace', async ({ page, request }) => {
    await ready(request, 18)
    await waitForStatus(request, 18, 'succeeded')
    const s = await steps(request, 18)
    expect(s.filter((x) => x.node_name === 'Planner').map((p) => p.outcome)).toEqual(['research', 'done'])
    await page.goto(rp('/runs/18/1'))
    const view = page.getByTestId('run-view')
    await expect(view).toHaveAttribute('data-run-status', 'succeeded')
    // the timeline row carries the swarm chips
    const row = page.locator('[data-testid="step-row"][data-step$="-research"]')
    await expect(row).toHaveCount(1)
    await expect(row.getByTestId('swarm-row')).toBeVisible()
    for (const i of [1, 2, 3]) await expect(row.getByTestId('swarm-row').getByTestId(`swarm-${i}`)).toBeVisible()
    await row.getByTestId('step-toggle').click()
    const research = row.getByTestId('research-view')
    await expect(research).toBeVisible()
    await expect(research.locator('[data-testid^="research-agent-"]')).toHaveCount(3)
    for (const i of [1, 2, 3]) await expect(research.getByTestId(`research-agent-${i}`)).toHaveAttribute('data-status', 'succeeded')
    await expect(research.getByTestId('research-answer-2')).toContainText('Fake research answer')
    await expect(research.getByTestId('research-answer-2').getByRole('link')).toHaveAttribute('href', 'https://example.invalid/research/2')
    // agent 2's own trace (its WebSearch call), not agent 1's
    await research.getByTestId('agent-2-tab-trace').click()
    const agent2 = research.getByTestId('research-agent-2')
    await expect(agent2.getByTestId('trace-view')).toBeVisible()
    await expect(agent2.getByTestId('trace-view')).toContainText('WebSearch')
    await expect(agent2.getByTestId('trace-view')).toContainText('Fake research question 2')
    await research.getByTestId('agent-1-tab-prompt').click()
    await expect(research.getByTestId('research-agent-1')).toContainText('Your question (#1)')
  })

  test('[fake:noop]: the Coder changes nothing, Verify task waits; the note sends the run back to the Planner', async ({ page, request }) => {
    await ready(request, 19)
    await page.goto(wp())
    const c = reviewList(page).getByTestId('card-19')
    await expect(c).toBeVisible({ timeout: 60_000 })
    await expect(c.getByTestId('review-19')).toContainText('Verify task')
    await c.getByTestId('answer-19').click()
    const panel = page.getByTestId('review-panel')
    await expect(panel.getByTestId('review-form')).toHaveAttribute('data-kind', 'verify')
    await expect(panel.getByTestId('review-output')).toContainText('already tidy')
    await panel.getByTestId('review-note').fill('It is messy: split the loader from the validator.')
    await panel.getByTestId('review-note').press('ControlOrMeta+Enter') // the keyboard shortcut sends
    await expect(panel).toHaveCount(0)
    await expect.poll(async () => card(page, 19).getAttribute('data-column'), { timeout: 90_000 }).toBe('done')
    const s = await steps(request, 19)
    expect(s.filter((x) => x.node_name === 'Planner')).toHaveLength(2)
    expect(s.filter((x) => x.node_name === 'Coder').map((x) => x.outcome)).toEqual(['no_changes', 'done'])
    expect(s.find((x) => x.node_name === 'Verify task')).toMatchObject({ status: 'succeeded', outcome: 'answered' })
  })

  test('[fake:risk:high]: the card and the run page show a high risk badge', async ({ page, request }) => {
    await ready(request, 20)
    await expect.poll(async () => (await latestRun(request, 20))?.risk?.level ?? 'none', { timeout: 60_000 }).toBe('high')
    await page.goto(wp())
    await expect(page.getByTestId('risk-20')).toHaveAttribute('data-risk', 'high', { timeout: 30_000 })
    await page.goto(rp('/runs/20/1'))
    await expect(page.getByTestId('run-risk')).toContainText(/high/i)
    const labels = readFakeGithub().issues.find((i) => i.number === 20)!.labels
    expect(labels).toContain('mifal:risk:high')
  })

  test('Close: nothing to do ends the run without a PR and closes the issue', async ({ page, request }) => {
    await setAutonomy(request, 21, 2)
    await ready(request, 21)
    await page.goto(wp())
    const c = reviewList(page).getByTestId('card-21')
    await expect(c).toBeVisible({ timeout: 60_000 })
    await c.getByTestId('answer-21').click()
    const panel = page.getByTestId('review-panel')
    await panel.getByTestId('review-close').click()
    const confirm = panel.getByTestId('review-confirm')
    await expect(confirm).toBeVisible() // a confirm step inside the panel, not a browser dialog
    await confirm.getByTestId('close-note').fill('The flag was removed in v3.')
    await confirm.getByTestId('confirm-close').click()
    await expect(panel).toHaveCount(0)
    await waitForStatus(request, 21, 'succeeded', 30_000)
    // the issue is closed, so its claim ends and the card leaves the board (like any closed issue)
    await expect(card(page, 21)).toHaveCount(0, { timeout: 30_000 })
    const issue = readFakeGithub().issues.find((i) => i.number === 21)!
    expect(issue.state).toBe('closed')
    expect(issue.labels).not.toContain('mifal:needs-input')
    const s = await steps(request, 21)
    expect(s.find((x) => x.node_type === 'review')).toMatchObject({ status: 'succeeded', outcome: null })
  })
})

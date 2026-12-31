import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api, HttpError } from '@/lib/api/client'
import type { RunSummary } from '@/lib/api/types'
import { buildFailedRun, buildRun, buildSteps, checkResult, diffPatch, events, stepDetail, trace, verdict } from './fixtures'
import { RunView } from './RunView'
import { renderWithProviders } from './testUtils'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return {
    ...mod,
    api: {
      getRun: vi.fn(), listRuns: vi.fn(), getRunEvents: vi.fn(), getStep: vi.fn(), getTrace: vi.fn(), getStepFile: vi.fn(),
      cancelIssue: vi.fn(), retryIssue: vi.fn(), rerunReviews: vi.fn(), sendBack: vi.fn(), getWorkflowBoard: vi.fn(), listWorkflows: vi.fn(), listWorkflowTypes: vi.fn(),
      getShots: vi.fn(), getPublishSettings: vi.fn(), oneMoreRound: vi.fn(),
    },
  }
})
vi.mock('@/lib/api/events', () => ({ onTrace: () => () => {} }))

const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>
const summary = (seq: number): RunSummary => ({
  ticket: '42', seq, kind: 'issue', status: seq === 3 ? 'running' : 'failed', workflow_id: 'default', workflow_version: 1, issue: null,
  created_at: new Date().toISOString(), started_at: null, finished_at: null, duration_ms: null, cost_usd: 0.5, error: null, pr: null, current: [],
})

function setup(detail = buildRun(), seq = 2) {
  m.getRun.mockResolvedValue(detail)
  m.listRuns.mockResolvedValue([summary(3), summary(2), summary(1)])
  m.getRunEvents.mockResolvedValue(events)
  m.getStep.mockImplementation(async (_r: string, _t: string, _s: number, id: string) => {
    const step = detail.record.steps.find((s) => s.id === id)!
    if (step.verdict) return stepDetail(step, { verdict })
    if (step.node_type === 'check') return stepDetail(step, { result: checkResult })
    if (step.files.diff) return stepDetail(step, { diff_files: [{ path: 'src/api/issues.py', additions: 3, deletions: 1 }] })
    return stepDetail(step)
  })
  m.getTrace.mockResolvedValue({ entries: trace, next_offset: trace.length, done: false })
  m.getStepFile.mockImplementation(async (_r: string, _t: string, _s: number, _id: string, name: string) => (name === 'diff.patch' ? diffPatch : 'log text'))
  const onSelectSeq = vi.fn()
  renderWithProviders(<RunView ticket="42" seq={seq} onSelectSeq={onSelectSeq} />)
  return { onSelectSeq }
}

beforeEach(() => {
  vi.resetAllMocks()
  window.history.replaceState(null, '', '/')
})

describe('review depth badges', () => {
  it('flags a shallow review and a skipped reviewer', async () => {
    const run = buildRun()
    const reviewers = run.record.steps.filter((s) => s.role === 'reviewer')
    reviewers[0].shallow = true
    reviewers[1].status = 'skipped'
    reviewers[1].verdict = null
    reviewers[1].summary = 'No changes under web/**'
    setup(run)
    const shallowRow = (await screen.findAllByTestId('step-row')).find((r) => r.getAttribute('data-step') === reviewers[0].id)!
    expect(within(shallowRow).getByTestId('shallow-badge')).toHaveTextContent('shallow review')
    const skippedRow = (await screen.findAllByTestId('step-row')).find((r) => r.getAttribute('data-step') === reviewers[1].id)!
    expect(within(skippedRow).getByTestId('skipped-badge')).toBeInTheDocument()
    expect(skippedRow).toHaveTextContent('No changes under web/**')
    expect(screen.getAllByTestId('shallow-badge')).toHaveLength(1)
  })
})

describe('the wall (#1472)', () => {
  it('counts the tries the wall blocked, or would block in report mode, on the step row', async () => {
    const run = buildRun()
    const [on, report, none] = run.record.steps.filter((s) => s.role === 'reviewer')
    on.wall_mode = 'on'
    on.wall_blocked = 3
    report.wall_mode = 'report'
    report.wall_blocked = 2
    none.wall_mode = 'on'
    none.wall_blocked = 0
    setup(run)
    const rows = await screen.findAllByTestId('step-row')
    const row = (id: string) => rows.find((r) => r.getAttribute('data-step') === id)!
    expect(within(row(on.id)).getByTestId('wall-count')).toHaveTextContent('wall blocked 3')
    expect(within(row(report.id)).getByTestId('wall-count')).toHaveTextContent('wall would block 2')
    expect(within(row(none.id)).queryByTestId('wall-count')).toBeNull()
  })
})

describe('kept approvals', () => {
  it('labels a reviewer skipped because its approval was kept', async () => {
    const run = buildRun()
    const rev = run.record.steps.filter((s) => s.role === 'reviewer')[0]
    rev.status = 'skipped'
    rev.verdict = null
    rev.summary = 'Approved in round 1'
    rev.approved_round = 1
    setup(run)
    const row = (await screen.findAllByTestId('step-row')).find((r) => r.getAttribute('data-step') === rev.id)!
    expect(row).toHaveTextContent('Approved in round 1 (not re-run)')
    expect(within(row).getByTestId('skipped-badge')).toBeInTheDocument()
  })
})

describe('RunView', () => {
  it('renders the header, flow strip and steps in order', async () => {
    setup()
    expect(await screen.findByRole('heading', { level: 1 })).toHaveTextContent('Paginate the issues endpoint')
    expect(screen.getByTestId('current-steps')).toHaveTextContent('Coder')
    expect(screen.getByText('mifal/issue-42', { selector: ':not([hidden])' })).toBeInTheDocument()
    expect(screen.getByText('$1.37')).toBeInTheDocument()
    const rows = await screen.findAllByTestId('step-row')
    expect(rows.map((r) => r.getAttribute('data-step'))).toEqual([
      '01-start', '02-planner', '03-coder', '04-run-tests', '05-coder', '06-run-tests', '07-lint', '08-security-review',
      '09-architecture-review', '10-test-review', '11-style-review', '12-all-reviews', '13-coder',
    ])
    expect(screen.getAllByTestId('flow-chip')).toHaveLength(4) // the four reviewers are one group node
    expect(screen.getByTestId('flow-group-node')).toHaveTextContent('4 reviewers')
    expect(screen.getByTestId('run-picker')).toHaveTextContent('Run 2 of 3')
  })

  it('shows attempt badges, outcome chips and the parallel bracket', async () => {
    setup()
    await screen.findAllByTestId('step-row')
    expect(screen.getByText('attempt 3/4')).toBeInTheDocument()
    expect(screen.getAllByText('attempt 1/4')).toHaveLength(1)
    expect(screen.getAllByTestId('outcome-chip').map((c) => c.textContent)).toContain('fail → Coder (1/3)')
    const group = screen.getByTestId('parallel-group')
    expect(group).toHaveTextContent('parallel · 4')
    expect(within(group).getAllByTestId('step-row')).toHaveLength(4)
    expect(screen.getByText('3 of 4 approved')).toBeInTheDocument()
    expect(screen.getAllByText('Approved')).toHaveLength(3)
    expect(screen.getAllByText('Changes requested')).toHaveLength(1)
  })

  it('expands the running step by default and toggles rows with the keyboard', async () => {
    setup()
    const rows = await screen.findAllByTestId('step-row')
    const btn = (id: string) => within(rows.find((r) => r.getAttribute('data-step') === id)!).getByTestId('step-toggle')
    expect(btn('13-coder')).toHaveAttribute('aria-expanded', 'true')
    expect(btn('03-coder')).toHaveAttribute('aria-expanded', 'false')
    btn('03-coder').focus()
    await userEvent.keyboard('{Enter}')
    expect(btn('03-coder')).toHaveAttribute('aria-expanded', 'true')
    expect(window.location.hash).toBe('#step-03-coder')
    // multiple rows stay open
    expect(btn('13-coder')).toHaveAttribute('aria-expanded', 'true')
    await userEvent.keyboard(' ')
    expect(btn('03-coder')).toHaveAttribute('aria-expanded', 'false')
  })

  it('opens a deep-linked step from the hash', async () => {
    window.history.replaceState(null, '', '/#step-09-architecture-review')
    setup()
    const row = (await screen.findAllByTestId('step-row')).find((r) => r.getAttribute('data-step') === '09-architecture-review')!
    expect(within(row).getByTestId('step-toggle')).toHaveAttribute('aria-expanded', 'true')
    expect(await screen.findByTestId('verdict-view')).toBeInTheDocument()
  })

  it('shows the verdict of a reviewer step grouped by severity', async () => {
    setup()
    const row = (await screen.findAllByTestId('step-row')).find((r) => r.getAttribute('data-step') === '09-architecture-review')!
    await userEvent.click(within(row).getByTestId('step-toggle'))
    const view = await screen.findByTestId('verdict-view')
    expect(within(view).getAllByTestId('finding')).toHaveLength(3)
    expect(within(view).getByText('Blocking')).toBeInTheDocument()
    expect(within(view).getByText('src/api/issues.py:88')).toBeInTheDocument()
  })

  it('shows check results with the details tree', async () => {
    setup()
    const row = (await screen.findAllByTestId('step-row')).find((r) => r.getAttribute('data-step') === '04-run-tests')!
    await userEvent.click(within(row).getByTestId('step-toggle'))
    const res = await screen.findByTestId('check-result')
    expect(res).toHaveTextContent('3 tests failing')
    expect(res).toHaveTextContent('exit 1')
    expect(within(res).getByTestId('json-tree')).toBeInTheDocument()
  })

  it('opens the diff tab with a file list', async () => {
    setup()
    const row = (await screen.findAllByTestId('step-row')).find((r) => r.getAttribute('data-step') === '03-coder')!
    await userEvent.click(within(row).getByTestId('step-toggle'))
    await userEvent.click(await within(row).findByTestId('tab-diff'))
    const view = await screen.findByTestId('diff-view')
    expect(view).toHaveTextContent('2 files changed')
    expect(within(view).getAllByTestId('diff-file')).toHaveLength(2)
  })

  it('switches to the activity feed', async () => {
    setup()
    await screen.findAllByTestId('step-row')
    await userEvent.click(screen.getByRole('tab', { name: 'Activity' }))
    const feed = await screen.findByTestId('activity-feed')
    const highlights = events.filter((e) => !['step.started', 'step.finished', 'comment.updated'].includes(e.type))
    expect(within(feed).getAllByRole('listitem')).toHaveLength(highlights.length)
    await userEvent.click(screen.getByTestId('activity-filter-all'))
    expect(within(screen.getByTestId('activity-feed')).getAllByRole('listitem')).toHaveLength(events.length)
  })

  it('switches runs through the picker', async () => {
    const { onSelectSeq } = setup()
    await userEvent.click(await screen.findByTestId('run-picker'))
    await userEvent.click(await screen.findByRole('menuitem', { name: /Run 3/ }))
    expect(onSelectSeq).toHaveBeenCalledWith(3)
  })

  it('cancels a running run after confirmation', async () => {
    setup()
    m.cancelIssue.mockResolvedValue(summary(2))
    await userEvent.click(await screen.findByRole('button', { name: 'Cancel' }))
    await userEvent.click(await screen.findByRole('button', { name: 'Cancel run' }))
    await waitFor(() => expect(m.cancelIssue).toHaveBeenCalledWith('test', 42))
  })
})

describe('billing', () => {
  it('shows the cost and no badge on API credits', async () => {
    setup(buildRun({ billing: 'api' }))
    await screen.findByRole('heading', { level: 1 })
    expect(screen.getByText('$1.37')).toBeInTheDocument()
    expect(screen.queryByTestId('run-billing')).not.toBeInTheDocument()
    expect(screen.queryByTestId('run-billing-info')).not.toBeInTheDocument()
  })

  it('shows the subscription, the usage and the API price on hover', async () => {
    setup(buildRun({ billing: 'subscription' }))
    expect(await screen.findByTestId('run-billing')).toHaveTextContent('Subscription')
    expect(screen.getByLabelText(/^162k tokens: 98k fresh input · 40k cache read · 9\.0k cache write · 15k output/)).toBeInTheDocument()
    expect(screen.queryByText('$1.37')).not.toBeInTheDocument()
    await userEvent.hover(screen.getByTestId('run-billing-info'))
    expect(await screen.findByText(/Would have cost \$1\.37 on the API usage plan/)).toBeInTheDocument()
  })
})

describe('step cost in the timeline', () => {
  it('shows $0.00 with the token split for a step that has tokens but no cost', async () => {
    const run = buildRun()
    const step = run.record.steps.find((s) => s.node_type === 'agent')!
    step.cost_usd = 0
    step.tokens = { input: 100, output: 50, cache_read: 0, cache_write: 0 }
    setup(run)
    const row = (await screen.findAllByTestId('step-row')).find((r) => r.getAttribute('data-step') === step.id)!
    const cost = within(row).getByTestId('step-cost')
    expect(cost).toHaveTextContent('$0.00')
    expect(cost).toHaveAccessibleName(/150 tokens/)
  })

  it('shows "N of M met" on the Spec review row', async () => {
    const run = buildRun()
    const step = run.record.steps.find((s) => s.node_type === 'agent' && s.status === 'succeeded')!
    step.agent = '.mifal/agents/agent-spec.md'
    setup(run)
    m.getStep.mockImplementation(async () => stepDetail(step, { verdict: { ...verdict, spec: [
      { requirement: 'A', verdict: 'met', why: '', evidence: [] }, { requirement: 'B', verdict: 'missing', why: '', evidence: [] },
    ] } }))
    const row = (await screen.findAllByTestId('step-row')).find((r) => r.getAttribute('data-step') === step.id)!
    expect(await within(row).findByTestId('spec-met')).toHaveTextContent('1 of 2 met')
  })
})

describe('tokens', () => {
  const RUN = { input: 282, output: 54_104, cache_read: 7_083_451, cache_write: 784_848 }

  it('shows every kind in the header total and the steps plus other calls add up to it', async () => {
    const run = buildRun()
    const agents = run.record.steps.filter((s) => s.node_type === 'agent')
    for (const s of run.record.steps) s.tokens = { input: 0, output: 0, cache_read: 0, cache_write: 0 }
    agents[0].tokens = { input: 200, output: 54_050, cache_read: 7_000_000, cache_write: 773_699 }
    run.record.tokens = RUN
    setup(run)
    const stat = await screen.findByTestId('run-tokens')
    expect(stat).toHaveTextContent('7.9M tokens')
    expect(stat).toHaveAccessibleName('7.9M tokens: 282 fresh input · 7.1M cache read · 785k cache write · 54k output')
    expect(screen.getByTestId('run-tokens-compact')).toHaveTextContent('7.1M cache read') // the split without a hover, for touch
    await userEvent.hover(stat)
    const tip = await screen.findByTestId('run-tokens-tip')
    expect(tip).toHaveTextContent('7,922,685')
    const steps = Number(screen.getByTestId('run-tokens-steps').textContent!.replace(/,/g, ''))
    const other = Number(screen.getByTestId('run-tokens-other').textContent!.replace(/,/g, ''))
    expect(tip).toHaveTextContent('Merge and other calls')
    expect(steps + other).toBe(7_922_685)
    // the step carries the same split
    expect(screen.getAllByLabelText(/7\.8M tokens: 200 fresh input · 7\.0M cache read · 774k cache write · 54k output/).length).toBeGreaterThan(0)
  })

  it('has no other-calls line when the steps cover the run', async () => {
    const run = buildRun()
    run.record.tokens = run.record.steps.reduce((a, s) => ({
      input: a.input + s.tokens.input, output: a.output + s.tokens.output, cache_read: a.cache_read + s.tokens.cache_read, cache_write: a.cache_write + s.tokens.cache_write,
    }), { input: 0, output: 0, cache_read: 0, cache_write: 0 })
    setup(run)
    await userEvent.hover(await screen.findByTestId('run-tokens'))
    await screen.findByTestId('run-tokens-tip')
    expect(screen.queryByTestId('run-tokens-other')).not.toBeInTheDocument()
  })
})

describe('failed runs', () => {
  it('shows the error banner and retry actions, expanding the failed step', async () => {
    const failed13 = buildFailedRun()
    failed13.record.error = { reason: 'step_error', message: 'Agent crashed: connection reset', step: '13-coder' }
    const { onSelectSeq } = setup(failed13)
    const banner = await screen.findByTestId('error-banner')
    expect(banner).toHaveTextContent('Agent crashed')
    const rows = await screen.findAllByTestId('step-row')
    const failed = rows.find((r) => r.getAttribute('data-step') === '13-coder')!
    expect(within(failed).getByTestId('step-toggle')).toHaveAttribute('aria-expanded', 'true')
    m.retryIssue.mockResolvedValue(summary(3))
    await userEvent.click(screen.getByRole('button', { name: /Resume from failed step/ }))
    await waitFor(() => expect(m.retryIssue).toHaveBeenCalledWith('test', 42, { mode: 'resume' }))
    await waitFor(() => expect(onSelectSeq).toHaveBeenCalledWith(3))
    expect(screen.getByRole('button', { name: /Retry from scratch/ })).toBeInTheDocument()
  })
})

describe('replacing the work on a PR', () => {
  const facts = { reason: 'replaces_pr', code: 'replaces_pr', pr: 3 }
  const open = async () => {
    m.retryIssue.mockRejectedValueOnce(new HttpError(409, 'This replaces the work on PR #3', facts)).mockResolvedValue(summary(3))
    setup(buildFailedRun())
    await userEvent.click(await screen.findByRole('button', { name: /Retry from scratch/ }))
    await screen.findByTestId('replace-dialog')
  }

  it('Continue resumes', async () => {
    await open()
    await userEvent.click(screen.getByTestId('replace-continue'))
    await waitFor(() => expect(m.retryIssue).toHaveBeenLastCalledWith('test', 42, { mode: 'resume' }))
  })

  it('Start over confirms the replace', async () => {
    await open()
    await userEvent.click(screen.getByTestId('replace-confirm'))
    await waitFor(() => expect(m.retryIssue).toHaveBeenLastCalledWith('test', 42, { mode: 'scratch', confirm_replace: true }))
  })

  it('Cancel sends nothing', async () => {
    await open()
    await userEvent.click(screen.getByTestId('replace-cancel'))
    expect(m.retryIssue).toHaveBeenCalledTimes(1)
  })
})

describe('states', () => {
  it('shows a skeleton then a 404 state', async () => {
    m.getRun.mockRejectedValue(new HttpError(404, 'not found'))
    m.listRuns.mockResolvedValue([])
    renderWithProviders(<RunView ticket="42" seq={9} onSelectSeq={() => {}} />)
    expect(screen.getByTestId('run-skeleton')).toBeInTheDocument()
    expect(await screen.findByText('Run not found')).toBeInTheDocument()
  })

  it('shows the queued state', async () => {
    const d = buildRun({ status: 'queued', started_at: null }, [])
    m.getRun.mockResolvedValue(d)
    m.listRuns.mockResolvedValue([summary(2)])
    m.getWorkflowBoard.mockResolvedValue({ cards: [{ number: 42, queue_pos: 3, run: { status: 'queued' } }, { number: 7, queue_pos: 1, run: { status: 'queued' } }] })
    renderWithProviders(<RunView ticket="42" seq={2} onSelectSeq={() => {}} />)
    expect(await screen.findByText(/Waiting for a free slot · position 2/)).toBeInTheDocument()
    expect(screen.getByText(/This run is queued/)).toBeInTheDocument()
  })

  it('shows Publish shots only when the ticket has built shots', async () => {
    m.getRun.mockResolvedValue(buildRun({ status: 'queued', started_at: null }, []))
    m.listRuns.mockResolvedValue([summary(2)])
    m.getWorkflowBoard.mockResolvedValue({ cards: [] })
    m.getShots.mockResolvedValue({ available: false, count: 0, folder: null, target: 'tickets/42/shots' })
    const first = renderWithProviders(<RunView ticket="42" seq={2} onSelectSeq={() => {}} />)
    await screen.findByTestId('run-header')
    await waitFor(() => expect(m.getShots).toHaveBeenCalledWith(expect.anything(), 42))
    expect(screen.queryByTestId('run-publish-shots')).toBeNull()
    first.unmount()
    m.getShots.mockResolvedValue({ available: true, count: 3, folder: 'docs/design/42-x/built', target: 'tickets/42/shots' })
    m.getPublishSettings.mockResolvedValue({ settings: { mode: 'site', dir: 'public', base_url: null }, effective_mode: 'site', reason: null })
    renderWithProviders(<RunView ticket="42" seq={2} onSelectSeq={() => {}} />)
    const button = await screen.findByTestId('run-publish-shots')
    expect(button.className).toContain('max-md:min-h-11')
  })

  it('shows the workflow name and version in the header', async () => {
    m.getRun.mockResolvedValue(buildRun({ status: 'queued', started_at: null }, []))
    m.listRuns.mockResolvedValue([summary(2)])
    m.getWorkflowBoard.mockResolvedValue({ cards: [] })
    m.listWorkflows.mockResolvedValue([{ meta: { id: 'default', name: 'Development', type: 'dev' } }])
    m.listWorkflowTypes.mockResolvedValue([{ id: 'dev', name: 'Development', icon: 'code', color: 'blue', builtin: true, has_template: true }])
    renderWithProviders(<RunView ticket="42" seq={2} onSelectSeq={() => {}} />)
    await waitFor(() => expect(screen.getByTestId('run-workflow')).toHaveTextContent(/Development\s*· v1/))
  })
})

describe('one more round', () => {
  const PR = { number: 9, url: 'https://github.com/acme/app/pull/9' }
  const exhausted = (extra = {}) => {
    const d = buildFailedRun()
    Object.assign(d.record, { seq: 3, ...extra })
    m.listRuns.mockResolvedValue([{ ...summary(3), status: 'failed' }, summary(2), summary(1)])
    return d
  }

  it('shows for retries_exhausted with an open PR, fills in the findings and offers only a scratch retry', async () => {
    m.oneMoreRound.mockResolvedValue({ available: true, pr: 9, note: '- [blocking] Join drops the last verdict' })
    const d = exhausted()
    setup(d, 3)
    m.listRuns.mockResolvedValue([{ ...summary(3), status: 'failed' }, summary(2), summary(1)])
    const btn = await screen.findByTestId('run-one-more-round')
    expect(screen.queryByRole('button', { name: /Resume from failed step/ })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Retry from scratch/ })).toBeInTheDocument()
    await userEvent.click(btn)
    expect(await screen.findByTestId('send-back-note')).toHaveValue('- [blocking] Join drops the last verdict\n\n')
    m.sendBack.mockResolvedValue({ ...summary(4), kind: 'feedback', status: 'queued' })
    await userEvent.type(screen.getByTestId('send-back-note'), 'and the empty case')
    await userEvent.click(screen.getByTestId('send-back-confirm'))
    await waitFor(() => expect(m.sendBack).toHaveBeenCalledWith('test', 42, '- [blocking] Join drops the last verdict\n\nand the empty case'))
  })

  it('is absent when the server finds no open PR', async () => {
    m.oneMoreRound.mockResolvedValue({ available: false, pr: null, note: '' })
    setup(exhausted({ pr: PR }), 3)
    await screen.findByTestId('run-header')
    await waitFor(() => expect(m.oneMoreRound).toHaveBeenCalled())
    expect(screen.queryByTestId('run-one-more-round')).not.toBeInTheDocument()
  })

  it('is absent, and not asked for, for a failure that is not retries_exhausted', async () => {
    m.oneMoreRound.mockResolvedValue({ available: true, pr: 9, note: 'x' })
    const d = exhausted({ pr: PR })
    d.record.error = { reason: 'step_error', message: 'boom', step: '13-coder' }
    setup(d, 3)
    await screen.findByTestId('run-header')
    expect(screen.queryByTestId('run-one-more-round')).not.toBeInTheDocument()
    expect(m.oneMoreRound).not.toHaveBeenCalled()
    expect(screen.getByRole('button', { name: /Resume from failed step/ })).toBeInTheDocument()
  })
})

describe('send back to Coder', () => {
  const PR = { number: 9, url: 'https://github.com/acme/app/pull/9' }

  it('opens a dialog with the PR and sends the note', async () => {
    const { onSelectSeq } = setup(buildRun({ status: 'succeeded', pr: PR, seq: 3 }, buildSteps().slice(0, 11)), 3)
    const btn = await screen.findByTestId('run-send-back')
    expect(btn).toBeEnabled()
    await userEvent.click(btn)
    expect(await screen.findByTestId('send-back-explain')).toHaveTextContent('same branch and PR #9')
    m.sendBack.mockResolvedValue({ ...summary(3), kind: 'feedback', status: 'queued' })
    await userEvent.type(screen.getByTestId('send-back-note'), 'change X')
    await userEvent.click(screen.getByTestId('send-back-confirm'))
    await waitFor(() => expect(m.sendBack).toHaveBeenCalledWith('test', 42, 'change X'))
    await waitFor(() => expect(onSelectSeq).toHaveBeenCalledWith(3))
  })

  it('is hidden, with no notice, when the PR is merged', async () => {
    setup(buildRun({ status: 'succeeded', pr: { ...PR, state: 'merged' }, seq: 3 }, buildSteps().slice(0, 11)), 3)
    await screen.findByTestId('run-header')
    await waitFor(() => expect(m.listRuns).toHaveBeenCalled())
    expect(screen.queryByTestId('run-send-back')).not.toBeInTheDocument()
    expect(screen.queryByTestId('run-send-back-reason')).not.toBeInTheDocument()
  })

  it('is disabled on a run that is not the latest of the ticket', async () => {
    setup(buildRun({ status: 'succeeded', pr: PR, seq: 2 }, buildSteps().slice(0, 11)), 2)
    expect(await screen.findByTestId('run-send-back')).toBeDisabled()
    expect(screen.getByTestId('run-send-back-reason')).toHaveTextContent('Run 3 is the latest run')
  })

  it('opens with the failure of a failed merge in the note', async () => {
    m.getWorkflowBoard.mockResolvedValue({ merge_enabled: true, prod_verify: false, cards: [{ number: 42, state: 'open', merge_state: 'merge_failed', merge_detail: 'Rebase hit a conflict', run: { status: 'succeeded', kind: 'issue', seq: 3, pr: { ...PR, state: 'open' } } }] })
    setup(buildRun({ status: 'succeeded', pr: PR, seq: 3, workflow_id: 'default' }, buildSteps().slice(0, 11)), 3)
    const btn = await screen.findByTestId('run-send-back')
    await waitFor(() => expect(btn).toBeEnabled())
    await userEvent.click(btn)
    expect(await screen.findByTestId('send-back-note')).toHaveValue('The merge failed: Rebase hit a conflict\n\n')
  })

  it.each([
    ['no PR', buildRun({ status: 'succeeded', pr: null }, buildSteps().slice(0, 11))],
    ['a failed run', buildRun({ status: 'failed', pr: PR }, buildSteps().slice(0, 11))],
    ['an explore run', buildRun({ status: 'succeeded', kind: 'explore', pr: PR }, buildSteps().slice(0, 11))],
  ])('is absent for %s', async (_name, detail) => {
    setup(detail)
    await screen.findByTestId('run-header')
    expect(screen.queryByTestId('run-send-back')).not.toBeInTheDocument()
  })
})

describe('rerun reviews', () => {
  const PR = { number: 9, url: 'https://github.com/acme/app/pull/9' }

  it('shows the action for a succeeded run with a PR, and the confirm shows the estimate', async () => {
    const { onSelectSeq } = setup(buildRun({ status: 'succeeded', pr: PR }, buildSteps().slice(0, 11)))
    await userEvent.click(await screen.findByTestId('run-rerun-reviews'))
    expect(await screen.findByTestId('rerun-estimate')).toHaveTextContent('≈ $0.48')
    expect(m.rerunReviews).not.toHaveBeenCalled()
    m.rerunReviews.mockResolvedValue({ ...summary(3), kind: 'review', status: 'queued' })
    await userEvent.click(screen.getByTestId('rerun-confirm'))
    await waitFor(() => expect(m.rerunReviews).toHaveBeenCalledWith('test', 42))
    await waitFor(() => expect(onSelectSeq).toHaveBeenCalledWith(3))
  })

  it('shows it for a run waiting at a User review with a PR', async () => {
    setup(buildRun({ status: 'waiting', pr: PR }, buildSteps().slice(0, 11)))
    expect(await screen.findByTestId('run-rerun-reviews')).toBeInTheDocument()
  })

  it.each([
    ['no PR', buildRun({ status: 'succeeded', pr: null }, buildSteps().slice(0, 11))],
    ['a failed run', buildRun({ status: 'failed', pr: PR }, buildSteps().slice(0, 11))],
    ['an explore run', buildRun({ status: 'succeeded', kind: 'explore', pr: PR }, buildSteps().slice(0, 11))],
    ['a running run', buildRun({ status: 'running', pr: PR })],
  ])('hides the action for %s', async (_name, detail) => {
    setup(detail)
    await screen.findByTestId('run-header')
    expect(screen.queryByTestId('run-rerun-reviews')).not.toBeInTheDocument()
  })

  it('says the estimate is unknown without a previous reviewer', async () => {
    setup(buildRun({ status: 'succeeded', pr: PR }, buildSteps().slice(0, 7)))
    await userEvent.click(await screen.findByTestId('run-rerun-reviews'))
    expect(await screen.findByTestId('rerun-estimate')).toHaveTextContent('unknown')
  })
})

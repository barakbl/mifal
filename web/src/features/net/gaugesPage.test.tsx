import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import type { NetLoopState, NetRound, NetView } from '@/lib/api/types'
import GaugesPage from './GaugesPage'
import { pickNet, viewOf } from './gaugesView'

vi.mock('@/components/site-header', () => ({ SiteHeader: () => null }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { listNets: vi.fn(), getNetLoop: vi.fn(), pauseNetLoop: vi.fn(), resumeNetLoop: vi.fn(), setNetSettings: vi.fn(), startNet: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const net = (over: Partial<NetView> = {}): NetView => ({
  issue: 7, state: 'approved', scope: 'repo', paths: [], area: '', harness_issue: 8, check_folders: [],
  survey: {
    summary: '', languages: [], surfaces: [], counts: {}, outside_services: [], harness: null,
    targets: { surface: 100, reach: 90, mutation: 80 }, plateau_rounds: 2, budget_usd: 12, allowed_differences: [], reason: '',
  },
  ...over,
})
const none = { surface: null, reach: null, mutation: null }
const loop = (over: Partial<NetLoopState> = {}): NetLoopState => ({
  issue: 7, stop: { state: 'running', reason: '' }, gauges: none, rounds: [], children: [], spent_usd: 0, paused_reason: null,
  bugs: [], dead_code: [], survivors: [], weak: [], uncovered: [], unavailable: {}, round_open: false, check_step: null,
  user_paused: false, next_step: '', measuring: false, missing: [], programs: [], measured_on: '', result_sent: false, ...over,
})
const rounds: NetRound[] = [
  { n: 1, scenarios_added: 4, gauges: { surface: 38, reach: 51, mutation: null }, delta: { surface: 38, reach: 51, mutation: null }, cost_usd: 1, at: '' },
  { n: 2, scenarios_added: 3, gauges: { surface: 71, reach: 74, mutation: 63 }, delta: { surface: 33, reach: 23, mutation: null }, cost_usd: 1, at: '' },
]
const withRounds = { gauges: rounds[1].gauges, rounds }

const renderPage = () => renderApp(<GaugesPage />, { path: '/r/widgets/net/gauges', route: '/r/:repo/net/gauges' })

describe('the gauges page', () => {
  beforeEach(() => { stubMatchMedia(); vi.resetAllMocks(); m.listNets.mockResolvedValue([net()]) })

  it('says what a safety net is and offers the Build button when there is none', async () => {
    m.listNets.mockResolvedValue([])
    renderPage()
    const none = await screen.findByTestId('gauges-none')
    expect(none).toHaveTextContent('A safety net is a set of tests')
    expect(within(none).getByRole('button', { name: 'Build safety net' })).toBeEnabled()
    await userEvent.click(within(none).getByRole('button', { name: 'Build safety net' }))
    expect(await screen.findByTestId('net-dialog')).toBeInTheDocument()
  })

  it('says the survey is not done before there is a net that runs', async () => {
    m.listNets.mockResolvedValue([net({ state: 'ready' })])
    renderPage()
    const card = await screen.findByTestId('gauges-getting-ready')
    expect(card).toHaveTextContent('Waiting for your approval')
    expect(within(card).getByRole('button', { name: 'Review and approve' })).toHaveAttribute('href', '/r/widgets/net/7')
  })

  it('building: the harness comes first and the gauges say they are not measured yet', async () => {
    m.getNetLoop.mockResolvedValue(loop({ stop: { state: 'building_harness', reason: 'Waiting for the harness ticket #8.' }, next_step: 'The first round starts when the harness is merged.' }))
    renderPage()
    expect(await screen.findByTestId('gauges-status')).toHaveTextContent('Building the test harness')
    expect(screen.getByTestId('gauges-why')).toHaveTextContent('harness ticket #8')
    expect(screen.getByTestId('gauges-next')).toHaveTextContent('Next: The first round starts when the harness is merged.')
    expect(screen.getByTestId('gauges')).toHaveAttribute('data-view', 'building')
    expect(screen.getByTestId('gauge-surface-why')).toHaveTextContent('not measured yet')
  })

  it('first round: says it measures, and the gauges are empty with a reason', async () => {
    m.getNetLoop.mockResolvedValue(loop({ measuring: true, next_step: 'Measuring the gauges now.' }))
    renderPage()
    expect(await screen.findByTestId('gauges-status')).toHaveTextContent('Measuring the first round')
    expect(screen.getByTestId('gauges')).toHaveAttribute('data-view', 'first-round')
  })

  it('running: three gauges with target and change, a line over the rounds, what is missing and the findings', async () => {
    m.getNetLoop.mockResolvedValue(loop({
      ...withRounds, unavailable: {}, next_step: '2 tickets are being worked on. The next round starts when they are merged or closed.',
      missing: ['7 of 24 things it does still have no test that proves them', 'Code the tests run is 74%, the target is 90%'],
      bugs: [{ id: 'b1', scenario: 's', observed: 'The total is wrong with two items', why: '', ticket: null }],
      dead_code: [{ id: 'd1', file: 'old/report.py', lines: [1], reason: 'nothing calls it', status: 'waiting' }],
    }))
    renderPage()
    expect(await screen.findByTestId('gauges-status')).toHaveTextContent('Working on the missing tests')
    expect(screen.getByTestId('gauge-surface-value')).toHaveTextContent('71%')
    expect(screen.getByTestId('gauge-surface-delta')).toHaveTextContent('+33 last round')
    expect(screen.getByTestId('gauge-surface-target')).toBeInTheDocument()
    expect(screen.getByTestId('gauges-missing')).toHaveTextContent('Code the tests run is 74%')
    expect(screen.getByTestId('gauges-findings')).toHaveTextContent('The total is wrong with two items')
    expect(screen.getByTestId('gauges-findings')).toHaveTextContent('old/report.py: nothing calls it')
    expect(screen.getByTestId('gauge-mutation-value')).toHaveTextContent('63%')
    expect(screen.getByTestId('gauges-pause')).toBeEnabled()
    expect(screen.getByTestId('check-folders')).toBeInTheDocument()
  })

  it('gives the gauges and the history words and numbers for a screen reader', async () => {
    m.getNetLoop.mockResolvedValue(loop(withRounds))
    renderPage()
    await screen.findByTestId('gauges-status')
    expect(screen.getByRole('img', { name: 'Things it does: 71%, target 100%, +33 points since the last round' })).toBeInTheDocument()
    expect(screen.getByRole('img', { name: 'Code the tests run: 74%, target 90%, +23 points since the last round' })).toBeInTheDocument()
    expect(screen.getByRole('img', { name: 'Mistakes the tests catch over 2 rounds: round 1: —, round 2: 63%' })).toBeInTheDocument()
    expect(screen.getByRole('img', { name: 'Things it does over 2 rounds: round 1: 38%, round 2: 71%' })).toBeInTheDocument()
    expect(screen.getByRole('status')).toHaveAttribute('aria-live', 'polite')
    expect(screen.getByRole('region', { name: 'The three gauges' })).toBeInTheDocument()
  })

  it.each([
    ['queued', 'Waiting for a free slot', 'Other tickets are waiting for a run slot.'],
    ['usage_limit', 'Waiting for the Claude limit', 'The Claude usage limit is in effect.'],
  ] as const)('waiting on %s: says why and what comes next', async (reason, title, why) => {
    m.getNetLoop.mockResolvedValue(loop({ ...withRounds, stop: { state: 'paused', reason: why }, paused_reason: reason, next_step: 'It goes on by itself.' }))
    renderPage()
    expect(await screen.findByTestId('gauges-status')).toHaveTextContent(title)
    expect(screen.getByTestId('gauges-why')).toHaveTextContent(why)
    expect(screen.getByTestId('gauges-next')).toHaveTextContent('It goes on by itself.')
    expect(screen.getByTestId('gauges')).toHaveAttribute('data-view', 'waiting')
  })

  it('Pause and Go on', async () => {
    m.getNetLoop.mockResolvedValue(loop(withRounds))
    m.pauseNetLoop.mockResolvedValue(loop({ ...withRounds, user_paused: true, paused_reason: 'user', stop: { state: 'paused', reason: 'You paused the net.' }, next_step: 'Press Go on to continue.' }))
    m.resumeNetLoop.mockResolvedValue(loop(withRounds))
    renderPage()
    await userEvent.click(await screen.findByTestId('gauges-pause'))
    expect(await screen.findByTestId('gauges-status')).toHaveTextContent('Paused by you')
    expect(m.pauseNetLoop).toHaveBeenCalledWith('widgets', 7)
    expect(screen.queryByTestId('gauges-pause')).toBeNull()
    await userEvent.click(screen.getByRole('button', { name: /Go on/ }))
    await waitFor(() => expect(m.resumeNetLoop).toHaveBeenCalledWith('widgets', 7))
    expect(await screen.findByTestId('gauges-pause')).toBeInTheDocument()
  })

  it.each([
    ['targets_met', 'Done: every target is met'],
    ['plateau', 'Stopped: nothing new in the last rounds'],
    ['budget', 'Stopped: the budget is used'],
  ] as const)('done (%s): a calm summary with no controls and no internal words', async (state, title) => {
    m.listNets.mockResolvedValue([net({ state: 'closed' })])
    m.getNetLoop.mockResolvedValue(loop({ ...withRounds, stop: { state, reason: 'internal reason text' }, next_step: 'Nothing more is needed.', missing: state === 'targets_met' ? [] : ['Code the tests run is 74%, the target is 90%'],
      uncovered: state === 'targets_met' ? [] : ['route:GET /orders (missing)', 'route:POST /orders (weak)'] }))
    renderPage()
    expect(await screen.findByTestId('gauges-status')).toHaveTextContent(title)
    expect(screen.getByTestId('gauges')).toHaveAttribute('data-view', 'done')
    expect(screen.queryByTestId('gauges-why')).toBeNull()
    expect(screen.queryByTestId('gauges-pause')).toBeNull()
    expect(screen.queryByTestId('gauges-resume')).toBeNull()
    expect(screen.queryByTestId('check-folders')).toBeNull()
    const page = screen.getByTestId('gauges').textContent ?? ''
    for (const word of ['surface', 'mutation', 'harness', 'plateau', 'round']) expect(page.toLowerCase()).not.toContain(word + ' ')
    expect(screen.queryByText(/Mutation score|Surface coverage|Code reach/)).toBeNull()
    expect(page).not.toMatch(/\((missing|weak|covered)\)/)
    if (state !== 'targets_met') expect(screen.getByTestId('gauges-missing')).toHaveTextContent('GET /orders')
  })

  it('a net closed while it was running is shown as closed: no spinner, no old next step, no pause button', async () => {
    m.listNets.mockResolvedValue([net({ state: 'closed' })])
    m.getNetLoop.mockResolvedValue(loop({ ...withRounds, measuring: true, stop: { state: 'running', reason: '' }, next_step: 'Measuring the gauges now.' }))
    renderPage()
    const status = await screen.findByTestId('gauges-status')
    expect(status).toHaveTextContent('Closed')
    expect(status).not.toHaveTextContent(/Measuring|Working on|nothing new/)
    expect(screen.getByTestId('gauges')).toHaveAttribute('data-view', 'done')
    expect(screen.getByTestId('gauges-next')).toHaveTextContent('was closed')
    expect(screen.queryByTestId('gauges-pause')).toBeNull()
    expect(screen.queryByTestId('check-folders')).toBeNull()
  })

  it('cannot measure: each gauge says why and what to do, and Try again goes on', async () => {
    m.getNetLoop.mockResolvedValue(loop({
      stop: { state: 'cannot_measure', reason: 'No gauge could be measured.' }, next_step: 'Fix the cause shown on each gauge, then press Go on.',
      unavailable: { surface: 'no route was found. Next: check the folders', reach: 'the reach tool could not run. Next: fix the recipe', mutation: 'the test command failed on the untouched code. Next: make it pass' },
    }))
    m.resumeNetLoop.mockResolvedValue(loop())
    renderPage()
    expect(await screen.findByTestId('gauges-status')).toHaveTextContent('Cannot measure yet')
    expect(screen.getByTestId('gauge-mutation-why')).toHaveTextContent('the test command failed on the untouched code. Next: make it pass')
    expect(screen.getByTestId('gauge-surface-why')).toHaveTextContent('check the folders')
    await userEvent.click(screen.getByRole('button', { name: /Try again/ }))
    await waitFor(() => expect(m.resumeNetLoop).toHaveBeenCalled())
  })

  it('shows the same tests against each program, and which one the gauges were measured on', async () => {
    m.getNetLoop.mockResolvedValue(loop({
      ...withRounds, measured_on: 'python',
      programs: [{ name: 'python', passed: 12, failed: 0, reason: '' }, { name: 'go', passed: 9, failed: 3, reason: 'scenario a.spec.ts failed' }],
    }))
    renderPage()
    const python = await screen.findByTestId('program-python')
    expect(python).toHaveTextContent('All 12 tests pass.')
    expect(python).toHaveTextContent('measured here')
    expect(screen.getByTestId('program-go')).toHaveTextContent('9 pass, 3 fail.')
    expect(screen.getByTestId('program-go-reason')).toHaveTextContent('scenario a.spec.ts failed')
    expect(screen.getByTestId('program-results')).toHaveTextContent('were measured on python')
  })

  it('"Check new routes in" saves the folders', async () => {
    m.getNetLoop.mockResolvedValue(loop(withRounds))
    m.setNetSettings.mockResolvedValue(net({ check_folders: ['server', 'web'] }))
    renderPage()
    const input = await screen.findByLabelText(/Folders to check new routes in/)
    expect(screen.getByTestId('check-folders-save')).toBeDisabled()
    await userEvent.type(input, 'server, web')
    await userEvent.click(screen.getByTestId('check-folders-save'))
    await waitFor(() => expect(m.setNetSettings).toHaveBeenCalledWith('widgets', 7, { check_folders: ['server', 'web'] }))
  })

  it('shows the error of a load that failed', async () => {
    m.listNets.mockRejectedValue(new Error('boom'))
    renderPage()
    expect(await screen.findByTestId('gauges-error')).toBeInTheDocument()
  })
})

describe('which state a net is in', () => {
  it('maps the stop state to the page state', () => {
    expect(viewOf(undefined, undefined)).toBe('none')
    expect(viewOf(net({ state: 'ready' }), undefined)).toBe('getting-ready')
    expect(viewOf(net(), loop({ stop: { state: 'building_harness', reason: '' } }))).toBe('building')
    expect(viewOf(net(), loop())).toBe('first-round')
    expect(viewOf(net(), loop(withRounds))).toBe('running')
    expect(viewOf(net(), loop({ stop: { state: 'paused', reason: '' } }))).toBe('waiting')
    expect(viewOf(net(), loop({ stop: { state: 'plateau', reason: '' } }))).toBe('done')
    expect(viewOf(net(), loop({ stop: { state: 'cannot_measure', reason: '' } }))).toBe('cannot-measure')
  })

  it('shows the running net, else the newest closed one, else none', () => {
    const closed = (issue: number) => net({ issue, state: 'closed' })
    expect(pickNet([closed(1), net({ issue: 2 })])?.issue).toBe(2)
    expect(pickNet([closed(1), closed(3), net({ issue: 4, state: 'failed', survey: null })])?.issue).toBe(3)
    expect(pickNet([net({ issue: 4, state: 'failed', survey: null })])).toBeUndefined()
    expect(pickNet(undefined)).toBeUndefined()
  })
})

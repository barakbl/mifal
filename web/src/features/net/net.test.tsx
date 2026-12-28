import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import type { NetView, Survey } from '@/lib/api/types'
import { NetDialog, splitPaths } from './NetDialog'
import SurveyPage from './SurveyPage'

vi.mock('@/components/site-header', () => ({ SiteHeader: () => null }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { listNets: vi.fn(), startNet: vi.fn(), getNet: vi.fn(), retryNetSurvey: vi.fn(), approveNet: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const survey = (over: Partial<Survey> = {}): Survey => ({
  summary: '12 source files in python; 3 surfaces.',
  languages: [{ language: 'python', reach_available: true, mutation_available: true, tool: 'coverage.py' }],
  surfaces: [], counts: { http_route: 2, cli_command: 1 },
  outside_services: [{ name: 'api.stripe.com', strategy: 'record_replay_proxy' }],
  harness: { action: 'build', folder: 'e2e/net/harness', note: 'The first net also builds the harness.' },
  targets: { surface: 100, reach: 90, mutation: 80 }, plateau_rounds: 2, budget_usd: 12, allowed_differences: [], reason: '', ...over,
})
const net = (over: Partial<NetView> = {}): NetView => ({ issue: 7, state: 'ready', scope: 'repo', paths: [], area: '', harness_issue: null, survey: survey(), check_folders: [], ...over })

const renderDialog = () => renderApp(<NetDialog open onClose={() => {}} />, { path: '/r/widgets/net', route: '/r/:repo/net' })
const renderSurvey = () => renderApp(<SurveyPage />, { path: '/r/widgets/net/7', route: '/r/:repo/net/:issue' })

describe('NetDialog', () => {
  beforeEach(() => { stubMatchMedia(); vi.resetAllMocks() })

  it('starts on the whole repo and says the first net builds the harness (R1)', async () => {
    m.listNets.mockResolvedValue([])
    renderDialog()
    expect(await screen.findByTestId('scope-repo')).toHaveAttribute('aria-checked', 'true')
    expect(screen.getByTestId('net-harness-note')).toHaveTextContent('first net also builds the harness')
    m.startNet.mockResolvedValue(net())
    await userEvent.click(screen.getByTestId('net-start'))
    expect(m.startNet).toHaveBeenCalledWith('widgets', { scope: 'repo' })
  })

  it('needs paths or an area before it starts (R2)', async () => {
    m.listNets.mockResolvedValue([])
    renderDialog()
    await userEvent.click(await screen.findByTestId('scope-paths'))
    expect(screen.getByTestId('net-start')).toBeDisabled()
    await userEvent.type(screen.getByTestId('net-paths'), 'server/src/api, web/src')
    expect(screen.getByTestId('net-start')).toBeEnabled()
    m.startNet.mockResolvedValue(net({ scope: 'paths' }))
    await userEvent.click(screen.getByTestId('net-start'))
    expect(m.startNet).toHaveBeenCalledWith('widgets', { scope: 'paths', paths: ['server/src/api', 'web/src'] })
  })

  it('an area needs a name', async () => {
    m.listNets.mockResolvedValue([])
    renderDialog()
    await userEvent.click(await screen.findByTestId('scope-area'))
    expect(screen.getByTestId('net-start')).toBeDisabled()
    await userEvent.type(screen.getByTestId('net-area'), 'billing')
    expect(screen.getByTestId('net-start')).toBeEnabled()
  })

  it('links to the net already running instead of starting another (R3)', async () => {
    m.listNets.mockResolvedValue([net({ issue: 9, state: 'surveying' })])
    renderDialog()
    const box = await screen.findByTestId('net-running')
    expect(box).toHaveTextContent('already running')
    expect(screen.getByRole('link', { name: '#9' })).toHaveAttribute('href', '/r/widgets/net/9')
    expect(screen.queryByTestId('net-start')).toBeNull()
  })

  it('splits paths on lines and commas', () => {
    expect(splitPaths('a\n b ,c,,')).toEqual(['a', 'b', 'c'])
  })
})

describe('SurveyPage', () => {
  beforeEach(() => { stubMatchMedia(); vi.resetAllMocks() })

  it('shows the survey in progress (R4)', async () => {
    m.getNet.mockResolvedValue(net({ state: 'surveying', survey: null }))
    renderSurvey()
    expect(await screen.findByTestId('survey-surveying')).toBeInTheDocument()
  })

  it('shows the ready survey with editable defaults, and approves the edits (R5, R35, R45)', async () => {
    m.getNet.mockResolvedValue(net())
    m.approveNet.mockResolvedValue(net({ state: 'approved', harness_issue: 8 }))
    renderSurvey()
    expect(await screen.findByTestId('kind-http_route')).toHaveTextContent('2')
    expect(screen.getByTestId('survey-services')).toHaveTextContent('Record and replay proxy')
    expect(screen.getByTestId('target-reach')).toHaveValue('90')
    expect(screen.getByTestId('budget')).toHaveValue('12')
    await userEvent.clear(screen.getByTestId('target-reach'))
    await userEvent.type(screen.getByTestId('target-reach'), '70')
    await userEvent.click(screen.getByTestId('survey-approve'))
    expect(m.approveNet).toHaveBeenCalledWith('widgets', 7, expect.objectContaining({ targets: { surface: 100, reach: 70, mutation: 80 }, plateau_rounds: 2, budget_usd: 12 }))
  })

  it('blocks an out-of-range target', async () => {
    m.getNet.mockResolvedValue(net())
    renderSurvey()
    await userEvent.clear(await screen.findByTestId('target-surface'))
    await userEvent.type(screen.getByTestId('target-surface'), '120')
    expect(screen.getByTestId('survey-approve')).toBeDisabled()
  })

  it('shows reach and mutation as not available for a language without an adapter (R6)', async () => {
    m.getNet.mockResolvedValue(net({ survey: survey({ languages: [{ language: 'go', reach_available: false, mutation_available: false, tool: '' }] }) }))
    renderSurvey()
    expect(await screen.findByTestId('lang-go')).toHaveTextContent('reach not available, mutation not available')
    expect(screen.getByTestId('survey-unsupported')).toHaveTextContent('No coverage adapter for go')
  })

  it('shows why the survey failed and retries it (R7)', async () => {
    m.getNet.mockResolvedValue(net({ state: 'failed', survey: survey({ reason: 'No surfaces found.' }) }))
    m.retryNetSurvey.mockResolvedValue(net())
    renderSurvey()
    expect(await screen.findByTestId('survey-failed')).toHaveTextContent('No surfaces found.')
    await userEvent.click(screen.getByTestId('survey-retry'))
    expect(m.retryNetSurvey).toHaveBeenCalledWith('widgets', 7)
  })

  it('links every screen to the coverage gauges (f1)', async () => {
    m.getNet.mockResolvedValue(net())
    renderSurvey()
    const link = await screen.findByRole('link', { name: 'Coverage gauges' })
    expect(link).toHaveAttribute('data-action', 'nav')
    expect(link).toHaveAttribute('href', '/r/widgets/net/gauges')
  })
})

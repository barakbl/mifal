import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '@/lib/api/client'
import { NEW_CARD, YOUR_CALL_CARD } from '@/features/challenger/fixtures'
import { featuresOn } from '@/test/features'
import { ChallengerView } from './ChallengerView'
import { FAILED, makeScorecard, makeScorecardOut, REWORK } from './fixtures.challenger'
import { renderWithProviders } from './testUtils'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getFeatures: vi.fn(), getScorecard: vi.fn(), getRunChallenges: vi.fn(), makeScorecard: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>
const view = (status: 'succeeded' | 'failed' | 'running' = 'succeeded') => renderWithProviders(<ChallengerView ticket="1200" seq={1} status={status} />)

beforeEach(() => {
  vi.resetAllMocks()
  m.getFeatures.mockResolvedValue(featuresOn('mifal-1204-challenger'))
  m.getRunChallenges.mockResolvedValue([])
})

describe('Challenger view panel', () => {
  it('shows a clean pass with its head, tiles and cost bar, and no links or budget below it', async () => {
    m.getScorecard.mockResolvedValue(makeScorecardOut())
    view()
    expect(await screen.findByTestId('challenger-verdict')).toHaveTextContent('Clean pass')
    expect(screen.getByTestId('challenger-view')).toHaveTextContent('Scorecard · no model · $0.00')
    expect(screen.getByTestId('cv-plan')).toHaveTextContent('Plan rounds1')
    expect(screen.getByTestId('cv-questions')).toHaveTextContent('Questions2settled by you 1, the Coder 1')
    expect(screen.getByTestId('cv-checks')).toHaveTextContent('Failed checks0')
    expect(screen.getByTestId('cv-help')).toHaveTextContent('nobody')
    expect(screen.getByTestId('cv-cost')).toHaveTextContent('$3.50')
    expect(screen.getByTestId('cv-cost')).toHaveTextContent('Coder $2.50')
    expect(within(screen.getByTestId('cv-tiles')).getAllByTestId(/^cv-/)).toHaveLength(8)
    expect(screen.queryByTestId('cv-origin')).toBeNull()
    // D21: the links and the budget are gone
    expect(screen.queryByTestId('challenger-footer')).toBeNull()
    expect(screen.queryByTestId('budget-meter')).toBeNull()
    expect(screen.queryByRole('link', { name: 'Open the board' })).toBeNull()
  })

  it('shows rework: the share, the rounds, the serious findings and where it started', async () => {
    m.getScorecard.mockResolvedValue(makeScorecardOut(makeScorecard(REWORK)))
    view()
    expect(await screen.findByTestId('challenger-verdict')).toHaveTextContent('Passed with rework')
    expect(screen.getByTestId('challenger-view')).toHaveTextContent('35% of the cost was rework')
    expect(screen.getByTestId('cv-code')).toHaveTextContent('Code rounds3')
    expect(screen.getByTestId('cv-checks')).toHaveTextContent('Failed checks2tests 2')
    expect(screen.getByTestId('cv-serious')).toHaveTextContent('Serious findings21 fixed, 1 not confirmed')
    expect(screen.getByTestId('cv-help')).toHaveTextContent('Manager 1')
    expect(screen.getByTestId('cv-origin')).toHaveTextContent('Rework startedthe plan')
  })

  it('shows a failed run with its class, first cause and the other failed runs of the last 30 days as links (D22)', async () => {
    const seen = { count: 6, days: 30, runs: [{ ticket: '1181', seq: 1, finished_at: '2026-12-19T10:00:00Z' }, { ticket: '1179', seq: 2, finished_at: '2026-12-18T10:00:00Z' }] }
    m.getScorecard.mockResolvedValue(makeScorecardOut(makeScorecard(FAILED), seen))
    view('failed')
    const failed = await screen.findByTestId('challenger-failed')
    expect(failed).toHaveTextContent('Classchecks failed')
    expect(failed).toHaveTextContent('First causechecks failed: tests')
    expect(screen.getByTestId('cv-seen')).toHaveTextContent('6 times in 30 days')
    expect(within(failed).getByRole('link', { name: '#1181 · 19 Dec' })).toHaveAttribute('href', '/r/test/runs/1181/1')
    expect(within(failed).getAllByRole('link')).toHaveLength(2)
  })

  it('says the first time when no other run failed for the same reason', async () => {
    m.getScorecard.mockResolvedValue(makeScorecardOut(makeScorecard(FAILED), { count: 0, days: 30, runs: [] }))
    view('failed')
    expect(await screen.findByTestId('cv-seen')).toHaveTextContent('First time')
  })

  it('shows the card of the challenge raised after a look at this run, with the look\'s date and cost', async () => {
    m.getScorecard.mockResolvedValue(makeScorecardOut(makeScorecard(REWORK)))
    const mine = { ...YOUR_CALL_CARD, evidence: [{ type: 'run', ref: '1200/1', fact: 'x' }] }
    m.getRunChallenges.mockResolvedValue([{ ...NEW_CARD, id: 1, title: 'Other run', evidence: [{ type: 'run', ref: '9/1', fact: 'y' }] }, mine])
    view()
    const look = await screen.findByTestId('cv-look')
    expect(look).toHaveTextContent('The Challenger looked · 16 Dec')
    expect(look).toHaveTextContent(YOUR_CALL_CARD.title)
    expect(look).toHaveTextContent('Waiting')
    expect(look).not.toHaveTextContent('Other run')
  })

  it('offers "Make scorecard · free" for a run without one, and shows the card it makes', async () => {
    m.getScorecard.mockResolvedValue(null)
    m.makeScorecard.mockResolvedValue(makeScorecardOut())
    view()
    expect(await screen.findByTestId('challenger-not-scored')).toHaveTextContent('Not scored: this run has no scorecard.')
    expect(screen.queryByTestId('challenger-verdict')).toBeNull()
    await userEvent.click(screen.getByTestId('make-scorecard'))
    await waitFor(() => expect(m.makeScorecard).toHaveBeenCalledWith('test', '1200', 1))
    expect(await screen.findByTestId('challenger-verdict')).toHaveTextContent('Clean pass')
  })

  it('reads unknown fields as "unknown" and does not crash', async () => {
    m.getScorecard.mockResolvedValue(makeScorecardOut({ clean_pass: 'unknown', plan: 'unknown', code: 'unknown', review: 'unknown', help: 'unknown', money: 'unknown', rework: 'unknown', rework_origin: 'unknown', result: 'unknown' }))
    view()
    expect(await screen.findByTestId('cv-plan')).toHaveTextContent('unknown')
    expect(screen.getByTestId('cv-help')).toHaveTextContent('unknown')
    expect(screen.getByTestId('cv-cost')).toHaveTextContent('unknown')
    expect(screen.getByTestId('cv-tiles')).toBeInTheDocument()
  })

  it('renders nothing and asks for nothing while the toggle is off, or the run is not finished', async () => {
    m.getFeatures.mockResolvedValue(featuresOn())
    const off = view()
    await waitFor(() => expect(m.getFeatures).toHaveBeenCalled())
    expect(off.container.querySelector('[data-testid="challenger-view"]')).toBeNull()
    off.unmount()
    m.getFeatures.mockResolvedValue(featuresOn('mifal-1204-challenger'))
    const live = view('running')
    await waitFor(() => expect(m.getFeatures).toHaveBeenCalledTimes(2))
    expect(live.container.querySelector('[data-testid="challenger-view"]')).toBeNull()
    expect(m.getScorecard).not.toHaveBeenCalled()
  })
})

import { screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '@/lib/api/client'
import { featuresOn } from '@/test/features'
import { ChallengerView } from './ChallengerView'
import { FAILED, makeScorecard, makeScorecardOut, REWORK } from './fixtures.challenger'
import { renderWithProviders } from './testUtils'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getFeatures: vi.fn(), getScorecard: vi.fn(), getRunChallenges: vi.fn(), getChallengeBudget: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>
const view = (status: 'succeeded' | 'failed' | 'running' = 'succeeded') => renderWithProviders(<ChallengerView ticket="1200" seq={1} status={status} />)

beforeEach(() => {
  vi.resetAllMocks()
  m.getFeatures.mockResolvedValue(featuresOn('mifal-1204-challenger'))
  m.getRunChallenges.mockResolvedValue([])
  m.getChallengeBudget.mockResolvedValue(null)
})

describe('Challenger view panel', () => {
  it('shows a clean pass with its rows and the footer links', async () => {
    m.getScorecard.mockResolvedValue(makeScorecardOut())
    view()
    expect(await screen.findByTestId('challenger-verdict')).toHaveTextContent('Clean pass')
    expect(screen.getByTestId('cv-plan')).toHaveTextContent('2 questions asked, settled by you 1, the Coder 1')
    expect(screen.getByTestId('cv-checks')).toHaveTextContent('none')
    expect(screen.getByTestId('cv-help')).toHaveTextContent('nobody')
    expect(screen.getByTestId('cv-cost')).toHaveTextContent('$3.50')
    expect(screen.getByTestId('cv-origin')).toHaveTextContent('No rework.')
    const links = within(screen.getByTestId('challenger-footer'))
    expect(links.getByRole('link', { name: 'Open the board' })).toHaveAttribute('href', '/r/test/challenger')
    expect(links.getByRole('link', { name: 'Recap' })).toHaveAttribute('href', '/r/test/daily')
  })

  it('shows rework: the share, the rounds, the serious findings and where it started', async () => {
    m.getScorecard.mockResolvedValue(makeScorecardOut(makeScorecard(REWORK)))
    view()
    expect(await screen.findByTestId('challenger-verdict')).toHaveTextContent('Passed with rework')
    expect(screen.getByTestId('challenger-verdict')).toHaveTextContent('35% of the cost was rework')
    expect(screen.getByTestId('cv-code')).toHaveTextContent('3')
    expect(screen.getByTestId('cv-checks')).toHaveTextContent('2 (tests 2)')
    expect(screen.getByTestId('cv-review')).toHaveTextContent('2 serious findings: 1 fixed, 1 not confirmed')
    expect(screen.getByTestId('cv-help')).toHaveTextContent('Manager 1')
    expect(screen.getByTestId('cv-origin')).toHaveTextContent('Rework started at the plan.')
  })

  it('shows a failed run with its class, first cause and the earlier times', async () => {
    m.getScorecard.mockResolvedValue(makeScorecardOut(makeScorecard(FAILED)))
    view('failed')
    const failed = await screen.findByTestId('challenger-failed')
    expect(failed).toHaveTextContent('Class: the environment')
    expect(failed).toHaveTextContent('First cause: checks failed: tests')
    expect(failed).toHaveTextContent('Seen 2 times before')
  })

  it('names the challenge raised after a look at this run', async () => {
    m.getScorecard.mockResolvedValue(makeScorecardOut(makeScorecard(REWORK)))
    m.getRunChallenges.mockResolvedValue([
      { id: 1, target: 'run', title: 'Other run', state: 'open', created_at: '', evidence: [{ type: 'run', ref: '9/1' }] },
      { id: 2, target: 'run', title: 'Tests fail twice before the code is right', state: 'your_call', created_at: '', evidence: [{ type: 'run', ref: '1200/1' }] },
    ])
    view()
    const look = await screen.findByTestId('cv-look')
    expect(look).toHaveTextContent('Tests fail twice before the code is right')
    expect(look).toHaveTextContent('your call')
    expect(look).not.toHaveTextContent('Other run')
  })

  it('says not scored for a run from before the feature (404)', async () => {
    m.getScorecard.mockResolvedValue(null)
    view()
    expect(await screen.findByTestId('challenger-not-scored')).toHaveTextContent('Not scored: this run is from before the Challenger.')
    expect(screen.queryByTestId('challenger-verdict')).toBeNull()
  })

  it('reads unknown fields as "unknown" and does not crash', async () => {
    m.getScorecard.mockResolvedValue(makeScorecardOut({ clean_pass: 'unknown', plan: 'unknown', code: 'unknown', review: 'unknown', help: 'unknown', money: 'unknown', rework: 'unknown', rework_origin: 'unknown', result: 'unknown' }))
    view()
    expect(await screen.findByTestId('cv-plan')).toHaveTextContent('unknown')
    expect(screen.getByTestId('cv-help')).toHaveTextContent('unknown')
    expect(screen.getByTestId('cv-cost')).toHaveTextContent('unknown')
    expect(screen.getByTestId('cv-origin')).toHaveTextContent('unknown')
  })

  it('shows the budget meter at the cap with the way to the setting', async () => {
    m.getScorecard.mockResolvedValue(makeScorecardOut())
    m.getChallengeBudget.mockResolvedValue({ week: '2026-W52', resets_at: '2026-12-28T00:00:00+00:00', cap_usd: 20, spent_usd: 20, remaining_usd: 0, blocked: { reason: 'budget_cap', message: 'error: cap. next: raise it' } })
    view()
    const meter = await screen.findByTestId('budget-meter')
    expect(meter).toHaveTextContent('This week $20 of $20')
    expect(meter).toHaveTextContent('Paid work stopped')
    expect(meter).toHaveAttribute('href', '/r/test/challenger/budget')
    expect(screen.getByRole('link', { name: 'The cap is a setting' })).toHaveAttribute('href', '/r/test/settings#challenger')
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

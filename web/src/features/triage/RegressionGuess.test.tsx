import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { makeList, makeRepo, renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import { HttpError } from '@/lib/api/client'
import type { Regression } from '@/lib/api/types'
import { featuresOn } from '@/test/features'
import { makeTicket, makeTriage } from './fixtures'
import { RegressionGuess } from './RegressionGuess'
import TriagePage from './TriagePage'

vi.mock('@/components/site-header', () => ({ SiteHeader: () => null }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return {
    ...mod,
    api: {
      getTriage: vi.fn(), getAttention: vi.fn(), listRepos: vi.fn(), getFeatures: vi.fn(), getChallengeBudget: vi.fn(),
      getRegression: vi.fn(), regressionConfirm: vi.fn(), regressionChange: vi.fn(), regressionNone: vi.fn(),
    },
  }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>
const NOW = Date.parse('2026-12-21T12:00:00Z')

const reg = (over: Partial<Regression> = {}): Regression => ({
  number: 7, caused_by: null, source: null, computed_at: '', events: [], blocked: null,
  candidates: [{ ticket: 41, pr: 3, sha: 'abc', files: ['a.py'], reason: 'touched a.py', merged_at: '2026-12-19T10:00:00Z' }, { ticket: 42, pr: 4, sha: 'def', files: [], reason: 'same module' }],
  guess: { ticket: 41, why: 'it changed the parser this bug is in', cost_usd: 0.02 },
  ...over,
})
const card = () => renderApp(<RegressionGuess repo="widgets" number={7} now={NOW} />, { path: '/' , route: '/' })

beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia()
  m.getChallengeBudget.mockResolvedValue(null)
})

describe('RegressionGuess', () => {
  it('shows the guess with three actions', async () => {
    m.getRegression.mockResolvedValue(reg())
    card()
    expect(await screen.findByTestId('regression-why')).toHaveTextContent('#41 · it changed the parser this bug is in')
    expect(screen.getByTestId('regression-why')).toHaveTextContent("Agent's guess: #41")
    expect(screen.getByTestId('regression-pr')).toHaveTextContent('PR #3, merged 19 Dec')
    for (const name of ['Confirm #41', 'Change…', 'Not a regression']) expect(screen.getByRole('button', { name })).toBeEnabled()
  })

  it('Confirm posts to confirm and shows the result', async () => {
    m.getRegression.mockResolvedValueOnce(reg())
    m.regressionConfirm.mockResolvedValue({ number: 7, caused_by: 41, source: 'owner' })
    card()
    m.getRegression.mockResolvedValue(reg({ caused_by: 41, source: 'owner', events: [{ id: 1, at: '2026-12-21T11:00:00Z', kind: 'confirmed', who: 'dana', caused_by: 41, source: 'owner', why: '' }] }))
    await userEvent.click(await screen.findByRole('button', { name: 'Confirm #41' }))
    expect(m.regressionConfirm).toHaveBeenCalledWith('widgets', 7)
    await waitFor(() => expect(screen.getByTestId('regression-result')).toHaveTextContent('Confirmed #41'))
    expect(screen.getByTestId('regression-result')).toHaveTextContent('by dana')
    expect(screen.queryByRole('button', { name: 'Confirm #41' })).toBeNull()
  })

  it('Change opens the picker; a candidate and a typed number both post to change', async () => {
    m.getRegression.mockResolvedValue(reg())
    m.regressionChange.mockResolvedValue({ number: 7, caused_by: 42, source: 'owner' })
    card()
    await userEvent.click(await screen.findByRole('button', { name: 'Change…' }))
    expect(screen.getByTestId('regression-picker')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: /Use #42/ }))
    expect(m.regressionChange).toHaveBeenCalledWith('widgets', 7, 42)
    await waitFor(() => expect(screen.queryByTestId('regression-picker')).toBeNull())
    await userEvent.click(screen.getByRole('button', { name: 'Change…' }))
    await userEvent.type(await screen.findByLabelText('Ticket number'), '9')
    await userEvent.click(screen.getByRole('button', { name: 'Use this ticket' }))
    expect(m.regressionChange).toHaveBeenLastCalledWith('widgets', 7, 9)
  })

  it('shows Changed to #N after a change', async () => {
    m.getRegression.mockResolvedValue(reg({ caused_by: 42, source: 'owner', events: [{ id: 2, at: '2026-12-21T11:00:00Z', kind: 'changed', who: 'dana', caused_by: 42, source: 'owner', why: '' }] }))
    card()
    expect(await screen.findByTestId('regression-result')).toHaveTextContent('Changed to #42')
  })

  it('Not a regression posts to not-regression and shows it', async () => {
    m.getRegression.mockResolvedValueOnce(reg())
    m.regressionNone.mockResolvedValue({ number: 7, caused_by: 0, source: 'owner' })
    card()
    m.getRegression.mockResolvedValue(reg({ caused_by: 0, source: 'owner', events: [{ id: 3, at: '2026-12-21T11:30:00Z', kind: 'not_regression', who: 'dana', caused_by: 0, source: 'owner', why: '' }] }))
    await userEvent.click(await screen.findByRole('button', { name: 'Not a regression' }))
    expect(m.regressionNone).toHaveBeenCalledWith('widgets', 7)
    await waitFor(() => expect(screen.getByTestId('regression-result')).toHaveTextContent('Not a regression'))
  })

  it('shows the cap refusal and offers no Confirm', async () => {
    m.getRegression.mockResolvedValue(reg({ guess: null, blocked: 'error: the weekly cap is reached. next: raise it in Settings' }))
    card()
    expect(await screen.findByTestId('regression-blocked')).toHaveTextContent('error: the weekly cap is reached')
    expect(screen.queryByRole('button', { name: 'Confirm #41' })).toBeNull()
    expect(screen.getByRole('button', { name: 'Change…' })).toBeEnabled()
  })

  it('shows a refused answer inline', async () => {
    m.getRegression.mockResolvedValue(reg())
    m.regressionConfirm.mockRejectedValue(new HttpError(409, 'error: there is no guess. next: pick one'))
    card()
    await userEvent.click(await screen.findByRole('button', { name: 'Confirm #41' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('error: there is no guess')
  })
})

describe('Bugs found after merge on the Triage page', () => {
  it('lists only bug tickets with their guess, and only while the toggle is on', async () => {
    m.listRepos.mockResolvedValue(makeList([makeRepo()]))
    m.getAttention.mockResolvedValue({ items: [], counts: { total: 0, by_kind: {}, by_repo: {} } })
    m.getTriage.mockResolvedValue(makeTriage([makeTicket({ number: 7, labels: ['bug'] }), makeTicket({ number: 8, labels: ['feature'] })]))
    m.getRegression.mockResolvedValue(reg())
    m.getFeatures.mockResolvedValue(featuresOn())
    const off = renderApp(<TriagePage />, { path: '/triage', route: '/triage' })
    await screen.findAllByTestId('triage-row')
    expect(screen.queryByTestId('triage-bugs')).toBeNull()
    expect(m.getRegression).not.toHaveBeenCalled()
    off.unmount()
    m.getFeatures.mockResolvedValue(featuresOn('mifal-1204-challenger'))
    renderApp(<TriagePage />, { path: '/triage', route: '/triage' })
    const section = await screen.findByTestId('triage-bugs')
    expect(section).toHaveTextContent('Bugs found after merge')
    expect(screen.getAllByTestId('triage-bug-row')).toHaveLength(1)
    await waitFor(() => expect(screen.getByTestId('regression-why')).toBeInTheDocument())
    expect(m.getRegression).toHaveBeenCalledTimes(1)
  })
})

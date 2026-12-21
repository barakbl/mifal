import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api, HttpError } from '@/lib/api/client'
import { ChallengeThis } from './ChallengeThis'
import { BUDGET_UNDER } from './fixtures'

vi.mock('sonner', () => ({ toast: Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn() }) }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { listRepos: vi.fn(), challengeLook: vi.fn(), getChallengeBudgetFull: vi.fn(), listRuns: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const target = { subject: 'Run 12/1', run: '12/1', title: 'Challenge this run', suggestion: 'Why did review loop twice?' }
const page = (mobile = false) => {
  stubMatchMedia(mobile)
  return renderApp(<ChallengeThis target={target} />, { path: '/r/widgets/runs/12/1', route: '/r/:repo/runs/:t/:s' })
}

beforeEach(() => {
  vi.resetAllMocks()
  m.listRepos.mockResolvedValue({ repos: [], last_repo: null })
  m.getChallengeBudgetFull.mockResolvedValue(BUDGET_UNDER)
  m.listRuns.mockResolvedValue([])
})

describe('ChallengeThis', () => {
  it('opens a dialog with the prefilled question, the target and the cost', async () => {
    page()
    await userEvent.click(await screen.findByTestId('challenge-this'))
    expect(await screen.findByTestId('challenge-this-dialog')).toBeInTheDocument()
    expect(screen.getByTestId('ct-question')).toHaveValue('Why did review loop twice?')
    expect(screen.getByTestId('ct-target')).toHaveTextContent('Run 12/1')
    expect(screen.getByTestId('ct-cost')).toHaveTextContent('A look costs at most $1.00 · $13.60 left this week')
  })

  it('opens a bottom sheet on a phone', async () => {
    page(true)
    await userEvent.click(await screen.findByTestId('challenge-this'))
    expect(await screen.findByTestId('challenge-this-sheet')).toBeInTheDocument()
  })

  it('starts a look with the question and subject, and closes on a new card', async () => {
    m.challengeLook.mockResolvedValue({ outcome: 'card', challenge_id: 150, reason: '' })
    page()
    await userEvent.click(await screen.findByTestId('challenge-this'))
    await userEvent.click(await screen.findByTestId('ct-start'))
    expect(m.challengeLook).toHaveBeenCalledWith('widgets', { run: '12/1', question: 'Why did review loop twice?', subject: 'Run 12/1' })
    await waitFor(() => expect(screen.queryByTestId('challenge-this-dialog')).toBeNull())
  })

  it('shows why a look made no card, and a refused look', async () => {
    m.challengeLook.mockResolvedValueOnce({ outcome: 'dropped', challenge_id: null, reason: 'The evidence pointed at nothing.' })
    page()
    await userEvent.click(await screen.findByTestId('challenge-this'))
    await userEvent.click(await screen.findByTestId('ct-start'))
    expect(await screen.findByTestId('ct-result')).toHaveTextContent('The evidence pointed at nothing.')
    m.challengeLook.mockRejectedValueOnce(new HttpError(429, 'error: the weekly cap is reached. next: raise it'))
    await userEvent.click(screen.getByTestId('ct-start'))
    expect(await screen.findByTestId('ct-error')).toHaveTextContent('the weekly cap is reached')
  })

  it('is not shown while the Challenger is off', async () => {
    m.getChallengeBudgetFull.mockRejectedValue(new HttpError(404, 'off', { reason: 'feature_off' }))
    page()
    await waitFor(() => expect(m.getChallengeBudgetFull).toHaveBeenCalled())
    await waitFor(() => expect(screen.queryByTestId('challenge-this')).toBeNull())
  })
})

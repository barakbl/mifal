import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import type { Idea, IdeaMaturity } from '@/lib/api/types'
import { makeIdea } from './fixtures'
import { useMoveIdea } from './useMove'

const toastFn = vi.hoisted(() => Object.assign(vi.fn(), { error: vi.fn() }))
vi.mock('sonner', () => ({ toast: toastFn }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { listRepos: vi.fn(), patchIdea: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

function Harness({ idea, to, onTriage }: { idea: Idea; to: IdeaMaturity; onTriage: (i: Idea) => void }) {
  const { move, announcement } = useMoveIdea(onTriage)
  return (
    <>
      <button onClick={() => move(idea, to)}>go</button>
      <button onClick={() => move(idea, to, true, 'dup')}>undo</button>
      <p data-testid="said">{announcement}</p>
    </>
  )
}
const renderHarness = (idea: Idea, to: IdeaMaturity, onTriage = vi.fn()) =>
  renderApp(<Harness idea={idea} to={to} onTriage={onTriage} />, { path: '/r/widgets/ideas', route: '/r/:repo/ideas' })

beforeEach(() => {
  vi.clearAllMocks()
  stubMatchMedia(false)
  m.listRepos.mockResolvedValue({ repos: [], last_repo: null })
  m.patchIdea.mockResolvedValue({})
})

describe('useMoveIdea', () => {
  it('refuses to move an In work idea that has tickets, with a message', async () => {
    const onTriage = vi.fn()
    renderHarness(makeIdea(1, { maturity: 'in_work', ticket_number: 7, ticket_numbers: [7] }), 'spark', onTriage)
    await userEvent.click(await screen.findByText('go'))
    expect(m.patchIdea).not.toHaveBeenCalled()
    expect(toastFn.error).toHaveBeenCalled()
    expect(screen.getByTestId('said')).toHaveTextContent('has tickets')
  })

  it('opens Move to Triage for a move to In work and saves nothing', async () => {
    const onTriage = vi.fn()
    renderHarness(makeIdea(1), 'in_work', onTriage)
    await userEvent.click(await screen.findByText('go'))
    expect(onTriage).toHaveBeenCalledTimes(1)
    expect(m.patchIdea).not.toHaveBeenCalled()
  })

  it('an Undo into In work without a ticket number does nothing', async () => {
    renderHarness(makeIdea(1, { ticket_number: null }), 'in_work')
    await userEvent.click(await screen.findByText('undo'))
    expect(m.patchIdea).not.toHaveBeenCalled()
  })

  it('an Undo into Closed sends the old reason back', async () => {
    renderHarness(makeIdea(1, { maturity: 'ready' }), 'closed')
    await userEvent.click(await screen.findByText('undo'))
    await waitFor(() => expect(m.patchIdea).toHaveBeenCalledWith('widgets', 1, { maturity: 'closed', closed_reason: 'dup' }))
  })
})

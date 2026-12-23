import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import type { ModelMoveView } from '@/lib/api/types'
import { MoveModelsCard } from './MoveModelsCard'

vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getModelMove: vi.fn(), applyModelMove: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const OLD = 'claude-sonnet-5-5'
const NEW = 'claude-sonnet-5-6'
const three: ModelMoveView = {
  target: 'Sonnet 5.6 and Opus 5.6', count: 3, summary: '3 agents still use Sonnet 5.5',
  items: ['coder', 'reviewer', 'planner'].map((n) => ({ kind: 'agent' as const, where: `agent-${n}.md`, name: n, from_: OLD, to: NEW, family: 'sonnet' })),
}
const none: ModelMoveView = { ...three, count: 0, items: [], summary: '' }

beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia()
})

describe('MoveModelsCard', () => {
  it('says what still uses the older model and lists it before anything changes', async () => {
    m.getModelMove.mockResolvedValue(three)
    renderApp(<MoveModelsCard repo="widgets" />)
    expect(await screen.findByTestId('move-models-summary')).toHaveTextContent('3 agents still use Sonnet 5.5')
    await userEvent.click(screen.getByTestId('move-models-open'))
    const list = await screen.findByTestId('move-models-list')
    expect(list).toHaveTextContent('agent-coder.md')
    expect(list).toHaveTextContent('Sonnet 5.5')
    expect(list).toHaveTextContent('Sonnet 5.6')
    expect(m.applyModelMove).not.toHaveBeenCalled()
  })

  it('changes only after the confirm, then the card is gone', async () => {
    m.getModelMove.mockResolvedValueOnce(three).mockResolvedValue(none)
    m.applyModelMove.mockResolvedValue(three)
    renderApp(<MoveModelsCard repo="widgets" />)
    await userEvent.click(await screen.findByTestId('move-models-open'))
    await userEvent.click(await screen.findByTestId('move-models-confirm'))
    await waitFor(() => expect(m.applyModelMove).toHaveBeenCalledTimes(1))
    await waitFor(() => expect(screen.queryByTestId('move-models')).toBeNull())
    expect(m.applyModelMove).toHaveBeenCalledTimes(1)
  })

  it('is hidden when nothing uses an older model', async () => {
    m.getModelMove.mockResolvedValue(none)
    renderApp(<MoveModelsCard repo="widgets" />)
    await waitFor(() => expect(m.getModelMove).toHaveBeenCalled())
    expect(screen.queryByTestId('move-models')).toBeNull()
  })
})

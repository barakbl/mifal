import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { availableActions } from './lib'
import type { BoardCard, BoardColumn } from '@/lib/api/types'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { stackRebasePreview: vi.fn(), stackRebase: vi.fn() } }
})
vi.mock('@/lib/repo', async (orig) => ({ ...(await orig<typeof import('@/lib/repo')>()), useOptionalRepoId: () => 'test' }))
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))

import { api } from '@/lib/api/client'
import { CarriedNote } from './CarriedNote'

const m = api as unknown as { stackRebasePreview: ReturnType<typeof vi.fn>; stackRebase: ReturnType<typeof vi.fn> }

const PREVIEW = {
  case: 'carried_from_merged', blocker: 24, base: 'main', branch: 'mifal/issue-25',
  dropped: [{ sha: '1a2b3c4', subject: 'Add the table (#24)' }], kept: [{ sha: '5d6e7f8', subject: 'Show the table (#25)' }], warnings: [],
}

function renderNote() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={qc}><CarriedNote ticket={25} from={24} /></QueryClientProvider>)
}

describe('CarriedNote (#1489)', () => {
  beforeEach(() => { m.stackRebasePreview.mockReset(); m.stackRebase.mockReset() })

  it('says whose commits the PR carries, lists them in the dialog and rebases only after the confirm', async () => {
    m.stackRebasePreview.mockResolvedValue(PREVIEW)
    m.stackRebase.mockResolvedValue({ ...PREVIEW, changed: true, head: '9a8b7c6', kept_ref: 'refs/mifal/replaced/25-5d6e7f8', resumed_seq: null })
    renderNote()
    expect(screen.getByText(/Carries #24/)).toBeTruthy()
    fireEvent.click(screen.getByTestId('carried-rebase-25'))
    expect(m.stackRebase).not.toHaveBeenCalled()
    await screen.findByText(/Add the table \(#24\)/)
    fireEvent.click(screen.getByTestId('carried-rebase-confirm'))
    await waitFor(() => expect(m.stackRebase).toHaveBeenCalledWith('test', 25))
  })
})

describe('the card action', () => {
  const col = { id: 'done', name: 'Done', kind: 'done' } as unknown as BoardColumn
  const card = (extra: Partial<BoardCard>) =>
    ({ number: 25, title: 't', state: 'open', run: { status: 'succeeded', kind: 'issue', pr: { number: 9, url: 'u' } }, ...extra }) as unknown as BoardCard

  it('is offered only for a card that carries a merged blocker’s commits', () => {
    expect(availableActions(card({ carried_from: 24 }), col)).toContain('rebase_onto_base')
    expect(availableActions(card({ carried_from: null }), col)).not.toContain('rebase_onto_base')
  })
})

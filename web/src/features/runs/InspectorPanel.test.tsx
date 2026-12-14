import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '@/lib/api/client'
import type { InspectorNote, InspectorView, RunRecord } from '@/lib/api/types'
import { InspectorPanel } from './InspectorPanel'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getInspector: vi.fn(), undoManagerEvent: vi.fn(), sendInspectorNote: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const note = (over: Partial<InspectorNote> = {}): InspectorNote => ({
  id: 'n1', at: '2026-01-01T00:00:00Z', sibling: 7, source: 5, cause: 'src/shared.py changed', text: '**What changed** (in #5): the helper', why: 'The handoff names it',
  evidence: { files: ['src/shared.py'], contract: '', plan_ref: '' }, comment_id: 1, delivered: 'run 1', state: 'delivered', event_id: 11, ...over,
})
const view = (over: Partial<InspectorView> = {}): InspectorView => ({
  run: 1, parked: true, pending_events: 0, map_md: '# Map\n\n- #5 a\n- #7 b', journal_md: '## Wake-up 1\n\nLooked.', notes: [note()],
  skipped: [{ at: '2026-01-01T00:00:00Z', what: 'note to #9: other', why: 'the evidence does not name a file of the sibling' }], actions: [{ id: 11, at: '', text: '', ticket: 7, kind: 'action' }], ...over,
})
const record = { ticket: '3', seq: 1, kind: 'umbrella', status: 'waiting', workflow_id: 'default' } as unknown as RunRecord

function setup(r: RunRecord = record) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/r/widgets/runs/3/1']}>
        <Routes><Route path="/r/:repo/runs/:ticket/:seq" element={<InspectorPanel record={r} />} /></Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('InspectorPanel', () => {
  beforeEach(() => { vi.clearAllMocks(); m.getInspector.mockResolvedValue(view()) })

  it('shows the map, the notes, what it chose not to act on and the journal', async () => {
    setup()
    expect(await screen.findByTestId('inspector-map')).toHaveTextContent('#7 b')
    expect(screen.getByTestId('inspector-state')).toHaveTextContent('Parked')
    expect(screen.getByTestId('inspector-note')).toHaveTextContent('To #7')
    expect(screen.getByTestId('inspector-note')).toHaveTextContent('src/shared.py')
    expect(screen.getByTestId('inspector-skipped')).toHaveTextContent('does not name a file')
    expect(screen.getByTestId('inspector-journal')).toHaveTextContent('Wake-up 1')
  })

  it('undoes a sent note through the manager action', async () => {
    m.undoManagerEvent.mockResolvedValue({ ok: true, message: 'Hid the note to #7.' })
    setup()
    await userEvent.click(await screen.findByTestId('inspector-undo'))
    await waitFor(() => expect(m.undoManagerEvent).toHaveBeenCalledWith(expect.anything(), 11))
  })

  it('offers a suggested note to send and no Undo before it is sent', async () => {
    m.getInspector.mockResolvedValue(view({ notes: [note({ state: 'pending', event_id: null })] }))
    m.sendInspectorNote.mockResolvedValue({ ok: true, message: 'Sent' })
    setup()
    await userEvent.click(await screen.findByTestId('inspector-send'))
    expect(screen.queryByTestId('inspector-undo')).toBeNull()
    await waitFor(() => expect(m.sendInspectorNote).toHaveBeenCalledWith(expect.anything(), 3, 'n1'))
  })

  it('marks an undone note and shows nothing for another kind of run', async () => {
    m.getInspector.mockResolvedValue(view({ notes: [note({ state: 'hidden' })] }))
    setup()
    expect(await screen.findByTestId('inspector-note')).toHaveTextContent('Undone')
    expect(screen.queryByTestId('inspector-undo')).toBeNull()
  })

  it('renders nothing for a run that is not an umbrella run', () => {
    setup({ ...record, kind: 'issue' } as RunRecord)
    expect(screen.queryByTestId('inspector')).toBeNull()
    expect(m.getInspector).not.toHaveBeenCalled()
  })
})
